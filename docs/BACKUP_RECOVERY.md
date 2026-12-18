# FROSTLINE — Backup, Recovery & Disaster Operations Runbook

## 1. Recovery Objectives (Target)
- **RPO (Recovery Point Objective):** ≤ 5 minutes (Amazon RDS PostgreSQL automated continuous WAL archiving / Point-In-Time Recovery).
- **RTO (Recovery Time Objective):** ≤ 30 minutes (RDS PITR restore or Multi-AZ failover < 2 minutes; App Runner redeploy < 5 minutes).

---

## 2. Automated & Pre-Release Backup Policy

1. **Amazon RDS Automated Backups (`ap-south-1`):**
   - Backup retention period: **14 days** (minimum 7 days; 30 days recommended during Himalayan winter peak Nov–Apr).
   - Enable **Multi-AZ** deployment for automatic synchronous standby failover during hardware/AZ disruption.
   - Enable **KMS encryption** on DB storage and automated snapshots.
2. **Mandatory Pre-Migration Snapshot:**
   Before running `alembic upgrade head` in production, create an explicit named snapshot:
   ```bash
   aws rds create-db-snapshot \
     --region ap-south-1 \
     --db-instance-identifier frostline-prod-db \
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
     --source-db-instance-identifier frostline-prod-db \
     --target-db-instance-identifier frostline-prod-restored \
     --use-latest-restorable-time
   ```
2. **Logical Dump Restore (Local / Staging Drill):**
   ```bash
   pg_restore --clean --if-exists --no-owner --dbname="$DATABASE_URL_SYNC" frostline_backup_YYYYMMDD.dump
   ```
3. **Post-Restore Integrity Checklist (Mandatory):**
   - Confirm PostGIS extension is active: `SELECT PostGIS_Version();`
   - Confirm Alembic schema revision matches release: `uv run alembic current`
   - Run readiness check: `GET /api/v1/ready` → `200 OK`
   - Run cryptographic audit chain verification: `GET /api/v1/audit/verify` → `valid: true`
   - Trigger on-demand weather sync (`POST /api/v1/weather/districts/IN-HP-LS/sync`) so forecasts refresh immediately after recovery.

---

## 4. Background Weather Scheduler Recovery
- The built-in weather scheduler (`weather_scheduler_loop`) catches transient Open-Meteo errors per settlement without crashing the API process, records `consecutive_failures` in `GET /api/v1/metrics`, and never substitutes fake weather data.
- If `weather_scheduler.consecutive_failures >= 3`: inspect CloudWatch logs for outbound NAT/egress connectivity to `api.open-meteo.com`, verify stale indicators appear honestly in `/api/v1/weather/districts/IN-HP-LS/latest`, and run manual sync once network egress is restored.
