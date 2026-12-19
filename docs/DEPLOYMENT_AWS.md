# FROSTLINE — AWS Mumbai (`ap-south-1`) Infrastructure as Code & Deployment Guide

> **Honest Deployment Status:** All AWS CDK stacks (`infra/aws-cdk/`), container-packaged Python 3.12 Lambda workers (`apps/api/Dockerfile.lambda`), API container (`apps/api/Dockerfile`), and GitHub Actions OIDC pipelines (`.github/workflows/deploy-aws.yml`) are **synthesized, container-built, and verified locally via automated tests and security scans** — **not yet deployed to a live AWS account**. Live provisioning requires AWS credentials, an `ap-south-1` account, and Bedrock model enablement.

---

## 1. Reproducible AWS CDK Stack Architecture (`infra/aws-cdk/`)

See [ADR-001: App Runner vs. ECS Fargate](ADR_COMPUTE_APPRUNNER_VS_FARGATE.md) for the Stage 6 compute platform decision replacing maintenance-mode App Runner (`W3697`) with **ECS Fargate + WAFv2-protected ALB**.

| Stack | AWS Resources Provisioned | Security & Reliability Controls |
|---|---|---|
| **`FrostlineNetworkDataStack`** | VPC (2 AZs: `public`, `private-app`, `isolated-db`), KMS CMK (`enableKeyRotation: true`), RDS PostgreSQL 16 + PostGIS, Secrets Manager (DB, JWT, Scheduler token), Private S3 Evidence Bucket, Private S3 Web Bucket + CloudFront OAC, Regional WAFv2 WebACL, 2 Immutable ECR Repos (`frostline-api-<env>`, `frostline-workers-<env>`) | `PubliclyAccessible: false`, KMS at rest, strict SG chain (`ALB SG → API SG:8000 → RDS SG:5432`, `Worker SG → RDS SG:5432`), S3 `BLOCK_ALL` + `enforceSSL: true` + 90-day lifecycle, WAF rate-limit + OWASP Common/SQLi rules, ECR `IMMUTABLE` tags + `ScanOnPush: true` + same-account Lambda pull policy, RDS Multi-AZ & deletion protection in `production` |
| **`FrostlineComputeEventsStack`** | ECS Cluster (Container Insights v2), ECS Fargate Service (`apps/api/Dockerfile`, `AssignPublicIp: DISABLED`, CPU autoscaling, deployment circuit breaker + auto-rollback), Public ALB + direct `WAFv2::WebACLAssociation` + optional ACM TLS 1.3, Custom EventBridge Bus, KMS-encrypted SQS Queues + DLQs (`maxReceiveCount: 3`), 3 container-packaged Python 3.12 Worker Lambdas (`PackageType: Image` via `apps/api/Dockerfile.lambda`, zero inline stubs), EventBridge Schedulers (`30m` weather + `1m` outbox relay), KMS-encrypted SNS Topics, Human-Gated Step Functions Escalation Workflow | `FROSTLINE_SCHEDULER_MODE=external` (zero duplicate API cron), `FROSTLINE_MEDIA_STORAGE_BACKEND=s3`, `FROSTLINE_DB_SECRET_ARN` runtime RDS credential resolution, least-privilege `FROSTLINE_RUNTIME_ROLE=worker` (workers never read `JWT_SECRET_KEY`), `/api/v1/ready` target group health check, Step Functions never auto-dispatches rescue units without commander approval |
| **`FrostlineObservabilityCicdStack`** | CloudWatch Dashboard (`FROSTLINE-Operations-<env>-ap-south-1`), 10 Actionable CloudWatch Alarms (API 5xx/p95, Outbox/Risk DLQs, RDS connections/storage, Weather/EventProcessor Lambda errors, ECS CPU, ALB 5xx) wired to SRE SNS topic, GitHub Actions OIDC Provider + Environment-Scoped Deploy Role | Zero static AWS keys; OIDC trust strictly restricted to `repo:soham1105-tech/Frostline:environment:<env>`; `iam:PassRole` conditioned strictly on `ecs-tasks.amazonaws.com` & scoped to API execution/task roles only |

---

## 2. Estimated Monthly AWS Costs (`ap-south-1` Mumbai, Indicative)

| Service | Staging (Single-AZ, 1 NAT) | Production (Multi-AZ, 2 NAT) | Notes |
|---|---:|---:|---|
| RDS PostgreSQL 16 (`db.t4g.medium`, GP3) | ~\$55 | ~\$115 | Authoritative PostGIS DB + automated 14-day PITR |
| VPC NAT Gateways (1 vs 2 AZ) | ~\$35 | ~\$70 | Private ECS/Lambda egress for Open-Meteo & AWS APIs |
| ECS Fargate API + Application Load Balancer | ~\$32 | ~\$78 | 1 task (0.5 vCPU/1 GB) staging vs. 2 Multi-AZ tasks (1 vCPU/2 GB) prod + ALB |
| CloudFront + Private S3 (Web + Evidence) | ~\$2 | ~\$8 | Low egress; 90-day evidence lifecycle pruning |
| AWS WAFv2 WebACL (3 rules, attached to ALB) | ~\$8 | ~\$8 | Edge IP flood defense + OWASP Common/SQLi |
| EventBridge + Scheduler + SQS + Lambda (Image) + Step Functions + SNS | ~\$2 | ~\$6 | Mostly within AWS free tier at district/state scale |
| KMS CMK + Secrets Manager (3 secrets) + CloudWatch + 2 ECR Repos | ~\$7 | ~\$14 | 1 CMK ($\$1$) + 3 secrets ($\$1.20$) + Container Insights + logs |
| Amazon Bedrock (`ap-south-1`, usage-based) | Pay-per-token | Pay-per-token | Zero idle cost; deterministic core operates without Bedrock |
| **Estimated Baseline Total (excl. Bedrock tokens)** | **~\$141 / mo** | **~\$299 / mo** | *Indicative `ap-south-1` pricing; verify via AWS Pricing Calculator.* |

---

## 3. Local Validation Commands (Zero AWS Credentials Required)

```bash
cd infra/aws-cdk
npm ci
npm run typecheck
npm run test          # Runs aws-cdk-lib/assertions security & compliance suite
npm run synth:staging # Synthesizes staging CloudFormation templates (zero W3697 warnings)
npm run synth         # Synthesizes production CloudFormation templates (zero W3697 warnings)
```

---

## 4. Provisioning, Approval Gates, Migration & Rollback Procedures

### First-Time Provisioning (`ap-south-1`)
1. Bootstrap CDK once per AWS account/region: `npx cdk bootstrap aws://<ACCOUNT_ID>/ap-south-1`.
2. Build & push initial immutable SHA images for BOTH `apps/api/Dockerfile` (`frostline-api-<env>`) and `apps/api/Dockerfile.lambda` (`frostline-workers-<env>`).
3. Deploy staging stacks:
   ```bash
   npx cdk deploy --all \
     --context environment=staging \
     --context imageTag=<git-sha> \
     --context acmCertificateArn=<optional-ap-south-1-acm-cert-arn>
   ```
4. Run Alembic migrations from a private VPC bastion/one-off ECS task against RDS before opening traffic:
   ```bash
   DATABASE_URL_SYNC="postgresql+psycopg://..." uv run alembic upgrade head
   ```
5. Enable Amazon Bedrock model access (`ap-south-1`) in the AWS Console for `BEDROCK_MODEL_ID`.
6. Configure GitHub Environments (`staging` and `production` with **Required Reviewers** enabled on `production`):
   - **Secret:** `AWS_DEPLOY_ROLE_ARN` (from CDK output `GitHubDeployRoleArn`)
   - **Variables:** `ECR_API_REPOSITORY`, `ECR_WORKER_REPOSITORY`, `ECS_CLUSTER_NAME`, `ECS_SERVICE_NAME`, `S3_WEB_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID`, `VITE_API_BASE_URL`, `API_HEALTHCHECK_URL`.

### Zero-Guesswork Rollback Procedure
- **Automatic Bad-Deploy Rollback:** ECS Deployment Circuit Breaker (`enable: true, rollback: true`) automatically reverts the ECS Fargate service to the prior healthy task definition if `/api/v1/ready` fails.
- **Manual Coordinated API + Worker Rollback:** Trigger `.github/workflows/deploy-aws.yml` via `workflow_dispatch` with `rollback_image_tag=<previous-verified-git-sha>`. The pipeline skips rebuilding, registers an ECS task definition revision pinned to `<previous-verified-git-sha>`, updates all 3 Lambda worker functions to the matching immutable worker image SHA, waits for stability, and verifies `/api/v1/ready`.
- **Database Rollback:** Prefer forward-only migrations; for schema regressions, either apply verified reversible downgrade (tested in CI) or restore RDS via automated PITR (RPO ≤ 5 min, RTO ≤ 30 min — see [BACKUP_RECOVERY.md](BACKUP_RECOVERY.md)).
