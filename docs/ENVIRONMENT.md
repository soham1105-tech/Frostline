# FROSTLINE — Environment & Secrets Configuration Guide

Never commit `.env` files, AWS keys, database passwords, or JWT secrets to source control. In production (`FROSTLINE_ENV=production`), `frostline.core.config.Settings` enforces **fail-fast startup guards** that refuse to boot with placeholder secrets, default database passwords, or wildcard CORS origins (`*`).

---

## 1. Backend Environment Variables (`apps/api`)

| Variable | Required in Prod | Default (Dev Only) | Description |
|---|---|---|---|
| `FROSTLINE_ENV` | Yes | `development` | `development`, `test`, or `production`. Enables HSTS, disables `/docs` & `/redoc`, and activates strict secret/CORS guards in `production`. |
| `FROSTLINE_LOG_LEVEL` | No | `INFO` | Python structured JSON log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `DATABASE_URL` | Yes (Secret) | `postgresql+asyncpg://frostline:frostline_dev_change_me@localhost:5439/frostline` | Async SQLAlchemy connection string (`asyncpg`). |
| `DATABASE_URL_SYNC` | Yes (Secret) | `postgresql+psycopg://frostline:frostline_dev_change_me@localhost:5439/frostline` | Sync Alembic migration connection string (`psycopg`). |
| `FROSTLINE_DB_POOL_SIZE` | No | `10` | SQLAlchemy async connection pool size per worker. |
| `FROSTLINE_DB_MAX_OVERFLOW` | No | `20` | Maximum burst connections per worker. |
| `FROSTLINE_DB_POOL_RECYCLE_SECONDS` | No | `1800` | Recycle pooled connections every 30 min (prevents RDS idle resets). |
| `JWT_SECRET_KEY` | Yes (Secret) | dev placeholder | Minimum 32 chars (64-byte CSPRNG hex recommended). |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | No | `15` | Short-lived access token lifetime. |
| `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | No | `14` | Rotating refresh token family lifetime. |
| `CORS_ORIGINS` | Yes | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated exact origins (e.g., `https://app.frostline.in`). `*` is blocked in production. |
| `FROSTLINE_RATE_LIMIT_ENABLED` | No | `true` | Enables sliding-window rate limits on auth and community submissions. |
| `FROSTLINE_AUTH_RATE_LIMIT_PER_MIN` | No | `30` | Max `/auth/login` and `/auth/register` requests per client IP per minute. |
| `FROSTLINE_COMMUNITY_RATE_LIMIT_PER_MIN` | No | `30` | Max `/community/reports` submissions per authenticated user per minute. |
| `FROSTLINE_DEFAULT_REGION_CODE` | No | `IN-HP` | Default seeded Himalayan region (`Himachal Pradesh`). |
| `FROSTLINE_DEFAULT_DISTRICT_CODE` | No | `IN-HP-LS` | Default active operational district (`Lahaul-Spiti`). |
| `FROSTLINE_WEATHER_SCHEDULER_ENABLED` | No | `false` (`true` in prod) | Runs built-in Open-Meteo background sync loop inside FastAPI lifespan. |
| `FROSTLINE_WEATHER_SYNC_INTERVAL_MINUTES` | No | `30` | Periodic weather refresh cadence (minimum enforced: 5 min). |
| `FROSTLINE_WEATHER_FRESH_MINUTES` | No | `60` | Threshold below which forecast data is marked `fresh`. |
| `FROSTLINE_WEATHER_STALE_MINUTES` | No | `360` | Threshold above which forecast data is marked `expired`. |
| `AWS_REGION` | Yes (for AI) | `ap-south-1` | AWS region for Amazon Bedrock Converse API. |
| `BEDROCK_MODEL_ID` | Yes (for AI) | `anthropic.claude-3-5-sonnet-20241022-v2:0` | Enabled Bedrock model or inference profile ID. |
| `FROSTLINE_AGENT_TIMEOUT_SECONDS` | No | `45.0` | Hard timeout for Bedrock + Strands tool loop. |
| `FROSTLINE_AGENT_RATE_LIMIT_PER_MINUTE` | No | `12` | Max AI agent turns per user per minute. |

> **AWS Credentials:** Never pass static `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` into production containers. Use AWS App Runner's IAM Instance Role so `boto3` resolves temporary credentials automatically via the standard AWS credential chain.

---

## 2. Frontend Build Variables (`apps/web`)

| Variable | Required in Prod | Default | Description |
|---|---|---|---|
| `VITE_API_BASE_URL` | Yes | `http://localhost:8000/api/v1` | Full HTTPS API base URL baked into the production PWA bundle at build time (e.g., `https://api.frostline.in/api/v1`). |
