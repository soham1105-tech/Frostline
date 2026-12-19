# FROSTLINE — Backup, Recovery & Disaster Operations Runbook

## 1. Recovery Objectives (Target)
- **RPO (Recovery Point Objective):** ≤ 5 minutes (Amazon RDS PostgreSQL automated continuous WAL archiving / Point-In-Time Recovery).
- **RTO (Recovery Time Objective):** ≤ 30 minutes (RDS Multi-AZ automatic failover < 2 minutes; RDS PITR restore < 20 minutes; ECS Fargate + Lambda immutable image rollback < 5 minutes).

---

## 2. Automated & Pre-Release Backup Policy

1. **Amazon RDS Automated Backups (`ap-south-1`):**
   - Backup retention period: **14 days** in production (`7 days` in staging; `30 days` recommended during Himalayan winter peak Nov–Apr).
   - **Multi-AZ** enabled in production (`FrostlineNetworkDataStack`) for automatic synchronous standby failover and deletion protection.
   - **Customer-Managed KMS (`enableKeyRotation: true`)** encrypts RDS storage, automated backups, and snapshots.
2. **Mandatory Pre-Migration Snapshot:**
   Before running `alembic upgrade head` in production, create an explicit named snapshot:
   ```bash
   aws rds create-db-snapshot \
     --region ap-south-1 \
     --db-instance-identifier frostline-production-pg \
     --db-snapshot-identifier "frostline-pre-mig-$(date -u +%Y%m%dT%H%M%SZ)"
   ```
3. **Logical Export (Audit & Archive Copy):**
   ```bash
   pg_dump --format=custom --no-owner --no-privileges \
     "$DATABASE_URL_SYNC" \
     --file="frostline_backup_$(date -u +%Y%m%d).dump"
   ```

---

## 3. Restore & Verification Procedure

1. **Point-in-Time Restore (RDS):**
   ```bash
   aws rds restore-db-instance-to-point-in-time \
     --region ap-south-1 \
     --source-db-instance-identifier frostline-production-pg \
     --target-db-instance-identifier frostline-production-restored \
     --use-latest-restorable-time
   ```
2. **Logical Dump Restore (Local / Staging Drill):**
   ```bash
   pg_restore --clean --if-exists --no-owner --no-privileges \
     --dbname="$DATABASE_URL_SYNC" frostline_backup_YYYYMMDD.dump
   ```
3. **Post-Restore Integrity Checklist (Mandatory):**
   - Confirm PostGIS extension is active: `SELECT PostGIS_Version();`
   - Confirm Alembic schema revision matches release: `uv run alembic current`
   - Run readiness check: `GET /api/v1/ready` → `200 OK`
   - Run cryptographic audit chain verification: `GET /api/v1/audit/verify` → `valid: true`
   - Trigger on-demand weather sync (`POST /api/v1/weather/districts/IN-HP-LS/sync`) or invoke `frostline-weather-worker-<env>` so forecasts refresh immediately after recovery.

---

## 4. Application & Worker Rollback Runbook

1. **ECS Fargate Automatic Circuit Breaker:** If a new deployment fails `/api/v1/ready` checks, ECS automatically rolls back to the last stable task definition revision.
2. **Manual Coordinated Rollback (API + All 3 Lambda Workers):**
   - Run GitHub Actions workflow **Deploy FROSTLINE to AWS Mumbai (`ap-south-1`)** with `rollback_image_tag=<last-known-good-git-sha>`.
   - Pipeline repins ECS Fargate and all 3 ECR-packaged worker Lambdas (`frostline-weather-worker-<env>`, `frostline-outbox-relay-<env>`, `frostline-event-processor-<env>`) to that immutable SHA and runs the 5-attempt `/api/v1/ready` verification gate.
3. **Background Weather & Outbox Event Recovery:**
   - Weather ingestion uses transaction-scoped PostgreSQL advisory locks (`pg_try_advisory_xact_lock`) via EventBridge Scheduler (`rate(30 minutes)`); if Open-Meteo is unreachable, stale badges appear honestly and `weather.stale_detected` events emit without fabricating readings.
   - Domain events stuck in `domain_outbox_events` (`dead_letter`) can be replayed safely by Commanders/Admins via `POST /api/v1/events/outbox/{event_id}/replay` (audited in `audit_ledger`; downstream SQS consumers enforce `processed_events` idempotency).

---

## 5. Locally Verified DR & Migration Safety Drills (Stage 6 Evidence — 2026-12-19)

| Drill | Target | Command / Scope | Verified Result |
|---|---|---|---|
| **Backup & Restore Drill** | Local PostgreSQL 16 + PostGIS `3.4` (`frostline` → temporary `frostline_dr_verify`) | `pg_dump -Fc` → `createdb` → `pg_restore --no-owner --no-privileges` → PostGIS & table row checks → cleanup | **PASSED** (`PostGIS 3.4 USE_GEOS=1 USE_PROJ=1 USE_STATS=1`; exact parity: `2` districts, `9` settlements, `13` roads, `5` passes, `3` depots, `3` users, `31` audit ledger rows; temp DB cleanly dropped) |
| **Alembic Reversibility Drill** | `frostline_test` | `alembic downgrade 20261217_0007` (`0009 → 0008 → 0007`) → `alembic upgrade head` (`0007 → 0008 → 0009`) | **PASSED** (exit `0`, returned cleanly to `20261219_0009 (head)`) |
| **Live AWS RDS PITR Drill** | AWS `ap-south-1` | Requires provisioned AWS RDS instance & credentials | **Blocked — Not Yet Executed (No Live AWS Account)** |
