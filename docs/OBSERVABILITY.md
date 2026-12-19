# FROSTLINE — Observability Architecture & SRE Runbook

**Scope:** Structured JSON logging, W3C OpenTelemetry distributed tracing, AWS CloudWatch EMF metrics, deep dependency readiness, dashboards, and actionable alarms.

---

## 1. Local vs. Cloud-Dependent Capabilities

| Capability | Locally Verified (No AWS Account Required) | Cloud-Dependent (Requires AWS `ap-south-1`) |
|---|---|---|
| **Structured JSON Logs (`core/logging.py`)** | Yes — emits `timestamp`, `level`, `request_id`, `correlation_id`, `trace_id`, `span_id`, `duration_ms`, and auto-redacts secrets | CloudWatch Logs ingestion & Logs Insights queries on App Runner / Lambda |
| **Distributed Tracing (`core/telemetry.py`, `web/src/lib/telemetry.ts`)** | Yes — W3C `traceparent` propagated Frontend → FastAPI (`http.request`) → SQLAlchemy (`db.*`) → Transactional Outbox (`outbox.enqueue`); verified with `InMemorySpanExporter` | OTLP / AWS X-Ray collector export via `OTEL_EXPORTER_OTLP_ENDPOINT` |
| **CloudWatch EMF Metrics (`core/telemetry.py`)** | Yes — spec-compliant `_aws.CloudWatchMetrics` JSON formatting verified via unit tests | Automatic CloudWatch metric extraction from App Runner/Lambda stdout logs (`FROSTLINE_CLOUDWATCH_EMF_ENABLED=true`) |
| **Deep Readiness & Enriched Metrics (`/api/v1/ready`, `/api/v1/metrics`)** | Yes — live PostgreSQL, PostGIS, media storage, outbox backlog/DLQ, and weather freshness checks verified against PostGIS | App Runner health checks & external uptime synthetics |
| **CloudWatch Dashboard & Alarms (`infra/observability/`)** | Yes — JSON schemas validated locally (`cloudwatch-dashboard.json`, `cloudwatch-alarms.json`) | Provisioned via Stage 5 AWS CDK + SNS alarm topic |

---

## 2. End-to-End Trace & Correlation Flow

1. **Browser (`apps/web/src/lib/telemetry.ts`):** Every API call attaches `traceparent: 00-<trace_id>-<span_id>-01` and `X-Request-ID: web-<hex>`.
2. **FastAPI (`SecurityAndTelemetryMiddleware`):** Extracts W3C `traceparent`, starts an OpenTelemetry `SERVER` span (`http.request`), binds `request_id`, `correlation_id`, `trace_id`, and `span_id` into `ContextVar`s, and echoes `X-Request-ID`, `X-Correlation-ID`, and `traceparent` in response headers.
3. **PostgreSQL (`db/session.py`):** SQLAlchemy cursor hooks emit child `db.<op>` spans (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) without recording bound parameters (zero PII leakage).
4. **Domain Outbox (`events/publisher.py`):** `enqueue_domain_event` creates child `outbox.enqueue` spans and inherits the request's `correlation_id` so downstream SQS/Lambda consumers can correlate end-to-end.

---

## 3. SRE Operational Runbooks

### `#alarm-api-5xx` — Elevated API 5xx Errors (`>= 5` in 5m)
1. Check `GET /api/v1/ready` to isolate PostgreSQL, PostGIS, or S3 media storage failure.
2. Query CloudWatch Logs Insights filtering `status_code >= 500` and group by `route`, `error_type`, and `trace_id`.
3. Correlate `request_id` from user/client error reports to the exact exception trace; roll back latest App Runner revision if introduced by a fresh deployment.

### `#alarm-api-latency` — API p95 Latency > 1500 ms
1. Inspect `GET /api/v1/metrics` → `http.routes` to pinpoint slow endpoints and `db_pool` (`checkedout`, `overflow`).
2. Check RDS CloudWatch metrics (`CPUUtilization`, `DatabaseConnections`, `ReadLatency`).
3. Verify whether Open-Meteo or Bedrock upstream timeouts are saturating workers (note: deterministic emergency routes must remain fast regardless of Bedrock status).

### `#alarm-dlq-replay` — Outbox `dead_letter` or SQS DLQ > 0
1. Inspect failed events via `GET /api/v1/events/districts/{district_code}/outbox?status=dead_letter` (Commander/Admin) and inspect `last_error`.
2. Fix downstream root cause (EventBridge IAM, throttled consumer, or schema bug).
3. Replay safely via `POST /api/v1/events/districts/{district_code}/outbox/replay` (audited in `audit_ledger`; consumers deduplicate via `processed_events`).

### `#alarm-rds-health` — High RDS Connections / Low Free Storage
1. Inspect `db_pool` in `/api/v1/metrics` and confirm SSE streams are not leaking DB connections (SSE uses short-lived poll sessions by design).
2. Check RDS storage autoscaling and `weather_snapshots` / `domain_outbox_events` retention pruning.
3. For storage exhaustion, expand RDS allocated storage immediately (online operation) before connections lock.

### `#alarm-weather-stale` — Weather Scheduler Failures / Stale Forecasts
1. Verify EventBridge Scheduler execution logs and check `GET /api/v1/weather/districts/IN-HP-LS/latest` for `freshness_status`.
2. Trigger a safe advisory-locked manual resync via `POST /api/v1/weather/scheduled-sync` (Admin) or `POST /api/v1/weather/sync` (Commander/Responder).
3. Never suppress stale badges: deterministic isolation & survival engines automatically degrade confidence when forecasts exceed `FROSTLINE_WEATHER_STALE_MINUTES`.
