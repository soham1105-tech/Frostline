# ADR-001: Production API Compute — AWS App Runner vs. Amazon ECS on AWS Fargate

- **Status:** Accepted (Implemented in Stage 6 CDK Stacks)
- **Date:** 2026-12-19
- **Region:** AWS Mumbai (`ap-south-1`)
- **Decision Makers:** FROSTLINE Architecture & SRE Engineering

---

## 1. Context

FROSTLINE's FastAPI backend (`apps/api/Dockerfile`) requires:
1. Private VPC egress to authoritative RDS PostgreSQL 16 + PostGIS (`PRIVATE_ISOLATED` subnet).
2. Direct edge protection via Regional AWS WAFv2 (`ApiWafAcl` — IP rate limiting + AWS Managed Common & SQLi rules).
3. Long-lived Server-Sent Events (SSE) connections (`/api/v1/events/stream`) with graceful deregistration and reliable horizontal scaling.
4. Zero-downtime rolling deployments with automatic health-checked rollback (`/api/v1/ready`).
5. Low operational overhead (explicitly avoiding Kubernetes / EKS complexity).

During Stage 5 AWS CDK synthesis (`aws-cdk-lib` 2.x), CloudFormation validation emitted warning **`CloudFormation-Validate::W3697`**:
> `Resource type 'AWS::AppRunner::Service' / 'AWS::AppRunner::VpcConnector' is from a service in maintenance mode since 2026-03-31. Consider migrating to an alternative.`

---

## 2. Options Evaluated

| Criterion | AWS App Runner (Legacy Stage 5) | Amazon ECS on AWS Fargate + ALB (Selected) |
|---|---|---|
| **AWS Lifecycle Status** | **Maintenance mode since 2026-03-31 (`W3697`)** — no new feature investment; migration advised | **Tier-1 Strategic AWS Service** — actively developed, full `ap-south-1` parity |
| **Regional WAFv2 Integration** | **Cannot directly attach** Regional `AWS::WAFv2::WebACL` without fronting with ALB/CloudFront | **Native `AWS::WAFv2::WebACLAssociation`** directly on the ALB |
| **Private VPC & Security Groups** | Requires `VpcConnector` abstraction; limited ingress/egress control | First-class ENI per task (`awsvpc`, `AssignPublicIp: DISABLED`), strict `ALB SG → API SG:8000 → RDS SG:5432` chain |
| **Deployment Safety & Rollback** | Service-level rollout; manual rollback command | Native **ECS Deployment Circuit Breaker** (`enable: true, rollback: true`) auto-reverts failed `/api/v1/ready` releases |
| **Long-Lived SSE Connections** | 120-second request timeout constraint in App Runner ingress | Configurable ALB idle timeout + graceful 30s target deregistration for operational SSE |
| **Container Image Compatibility** | `apps/api/Dockerfile` (non-root Python 3.12) | **Exact same `apps/api/Dockerfile`** (zero code rewrite) |
| **Observability** | Basic service metrics | Native **ECS Container Insights v2**, ALB 5xx/latency metrics, structured CloudWatch EMF logs |
| **Baseline Cost (`ap-south-1`)** | ~\$15 staging / ~\$45 prod | ~\$32 staging (1 task + ALB) / ~\$78 prod (2 tasks + ALB) — ~+\$17–\$33/mo delta for WAFv2 attachment, Multi-AZ HA, and active AWS support |

---

## 3. Decision

**Adopt Amazon ECS on AWS Fargate + Application Load Balancer** as FROSTLINE's production and staging API compute platform in `infra/aws-cdk/lib/compute-events-stack.ts`.

### Why this is the right production choice:
1. **Eliminates deprecation risk:** Removes all `W3697` maintenance-mode resources (`AWS::AppRunner::Service`, `AWS::AppRunner::VpcConnector`) before any live AWS account is provisioned.
2. **Closes a real security gap:** Directly associates `networkData.wafAcl` (`AWS::WAFv2::WebACLAssociation`) with the public ALB, enforcing IP flood defense and OWASP Managed Rules before traffic reaches private Fargate tasks.
3. **Improves operational resilience:** Enables multi-AZ task placement (`desiredCount: 2` in production), CPU target-tracking autoscaling (`2–6` tasks), and automatic circuit-breaker rollback if `/api/v1/ready` fails during a release.
4. **Zero Kubernetes overhead:** Fully serverless Fargate compute with no EC2 nodes to patch and no EKS control-plane cost.

---

## 4. Consequences & Verification

- `infra/aws-cdk/lib/compute-events-stack.ts` provisions `FrostlineEcsCluster`, `FrostlineApiTaskDef`, `FrostlineApiService`, `FrostlineApiAlb`, `FrostlineApiTargetGroup`, and `ApiAlbWafAssociation`.
- `infra/aws-cdk/lib/observability-cicd-stack.ts` grants least-privilege `ecs:UpdateService` / `ecs:RegisterTaskDefinition` + `iam:PassRole` (conditioned on `ecs-tasks.amazonaws.com`) and monitors ECS CPU + ALB 5xx alarms.
- Optional ACM TLS termination (`--context acmCertificateArn=arn:aws:acm:ap-south-1:...`) automatically configures TLS 1.3 (`RECOMMENDED_TLS`) on port 443 and permanent HTTP→HTTPS 301 redirects on port 80.
