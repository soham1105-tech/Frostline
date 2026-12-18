# FROSTLINE — AWS Mumbai (`ap-south-1`) Production Deployment Guide

> **Honest Deployment Status:** This guide and its companion Docker/CI-CD artifacts (`apps/api/Dockerfile`, `docker/docker-compose.prod.yml`, `.github/workflows/deploy-aws.yml`) are deployment-ready, **not yet deployed to a live AWS account**. Provisioning and running these services requires paid AWS resources and IAM/Bedrock access in `ap-south-1`.

---

## 1. Practical AWS Mumbai Architecture (No Kubernetes)

Designed for minimal operational overhead, high reliability, and straightforward disaster recovery:

| Layer | AWS Service (`ap-south-1`) | Why This Choice | Paid AWS Resource / Credentials Required |
|---|---|---|---|
| **API Compute** | **AWS App Runner** (VPC Connector) | Managed HTTPS, autoscaling, zero cluster management, runs `apps/api/Dockerfile` directly | Paid (vCPU/RAM active + provisioned) |
| **Container Registry** | **Amazon ECR** | Private image registry for `frostline-api` | Paid (storage + transfer) |
| **Database + Spatial** | **Amazon RDS for PostgreSQL 16** (PostGIS enabled) | Managed PostGIS 3.4, automated PITR backups, KMS encryption, private subnet | Paid (db.t4g.medium / Multi-AZ recommended) |
| **Frontend PWA** | **Amazon S3 (private) + Amazon CloudFront (OAC)** | Fast edge delivery across Himachal Pradesh / India, automatic HTTPS via ACM | Paid (S3 storage + CloudFront egress) |
| **AI Agent** | **Amazon Bedrock** (`ap-south-1`) | Converse API via App Runner IAM Instance Role (zero static AWS keys) | Paid (per-token usage + Bedrock model access enabled in `ap-south-1`) |
| **Secrets** | **AWS Secrets Manager** | Runtime injection of `JWT_SECRET_KEY`, `DATABASE_URL`, `DATABASE_URL_SYNC` | Paid (per secret + API calls) |
| **DNS & TLS** | **Amazon Route 53 + AWS Certificate Manager (ACM)** | HTTPS custom domains (`app.<domain>`, `api.<domain>`) | Paid (Route 53 hosted zone; ACM public certs free) |
| **Logs & Alerts** | **Amazon CloudWatch Logs & Alarms** | Captures structured JSON logs (`frostline.http`, scheduler, errors) | Paid (ingestion/retention beyond free tier) |

---

## 2. Step-by-Step Provisioning Checklist (`ap-south-1`)

### Step 1: Networking & Amazon RDS PostgreSQL 16 + PostGIS
1. Create a VPC in `ap-south-1` with at least two private subnets (for RDS) and a security group allowing TCP `5432` **only** from the App Runner VPC Connector security group.
2. Provision **Amazon RDS PostgreSQL 16** (recommended `db.t4g.medium`, Multi-AZ for production, `Public access = No`, Storage encryption = Enabled, Automated backups = `14 days`).
3. Connect from a bastion or temporary private migration runner and verify PostGIS:
   ```sql
   CREATE EXTENSION IF NOT EXISTS postgis;
   SELECT PostGIS_Version();
   ```
4. Store `DATABASE_URL` (`postgresql+asyncpg://...`), `DATABASE_URL_SYNC` (`postgresql+psycopg://...`), and a 64-byte random `JWT_SECRET_KEY` in **AWS Secrets Manager**.

### Step 2: Amazon Bedrock Model Access (`ap-south-1`)
1. In the AWS Console (`ap-south-1`), open **Amazon Bedrock → Model access** and enable the configured foundation model (e.g., Anthropic Claude 3.5 Sonnet or Amazon Nova / regional inference profile available in `ap-south-1`).
2. Attach an IAM **Instance Role** to AWS App Runner granting least-privilege permissions:
   - `bedrock:InvokeModel`
   - `bedrock:InvokeModelWithResponseStream`
   - `secretsmanager:GetSecretValue` (scoped strictly to FROSTLINE secrets)

### Step 3: Run Database Migrations Before First Traffic
Run Alembic migrations against RDS from a private VPC task (never run unguarded schema migrations concurrently across multiple web workers):
```bash
DATABASE_URL_SYNC="postgresql+psycopg://..." uv run alembic upgrade head
```

### Step 4: Deploy API on AWS App Runner
1. Create ECR repository `frostline-api` in `ap-south-1`.
2. Build & push `apps/api/Dockerfile` (non-root container exposing port `8000`, health check `GET /api/v1/health`).
3. Create App Runner service attached to the VPC Connector, with:
   - Health check path: `/api/v1/ready`
   - Environment variables: `FROSTLINE_ENV=production`, `AWS_REGION=ap-south-1`, `CORS_ORIGINS=https://app.<your-domain>`, `FROSTLINE_WEATHER_SCHEDULER_ENABLED=true`, `BEDROCK_MODEL_ID=<your-enabled-model-id>`
   - Secrets Manager references: `JWT_SECRET_KEY`, `DATABASE_URL`, `DATABASE_URL_SYNC`.
4. Bind custom domain `api.<your-domain>` with automatic ACM TLS.

### Step 5: Deploy Offline-First PWA on S3 + CloudFront
1. Create a private S3 bucket (`Block all public access = ON`) in `ap-south-1`.
2. Create a CloudFront distribution with **Origin Access Control (OAC)** pointing to S3:
   - Custom domain: `app.<your-domain>` (ACM cert in `us-east-1` required by CloudFront)
   - Viewer protocol policy: `Redirect HTTP to HTTPS`
   - Custom error response: `403` / `404` → `/index.html` (`200`) for SPA routing
   - Attach a **Response Headers Policy** setting `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.
3. Configure GitHub Actions OIDC IAM Role (`secrets.AWS_DEPLOY_ROLE_ARN`) and environment variables (`ECR_API_REPOSITORY`, `APPRUNNER_SERVICE_ARN`, `S3_WEB_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID`, `VITE_API_BASE_URL`), then trigger `.github/workflows/deploy-aws.yml`.

### Step 6: Post-Deployment Verification Smoke Checks
1. `GET https://api.<domain>/api/v1/health` → `200 OK` + security headers + `X-Request-ID`.
2. `GET https://api.<domain>/api/v1/ready` → `200 OK` (`database: ok`, `postgis: ok`).
3. `GET https://api.<domain>/api/v1/agent/status` (authenticated) → `status: configured` in `ap-south-1`.
4. `GET https://api.<domain>/api/v1/metrics` (commander/admin) → live route latency, pool stats, and weather scheduler `last_status: ok`.
5. `GET https://api.<domain>/api/v1/audit/verify` (commander/admin) → `valid: true`.
