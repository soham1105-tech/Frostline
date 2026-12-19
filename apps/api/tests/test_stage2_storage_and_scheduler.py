"""Stage 2 TDD tests: Private S3 SSE-KMS evidence storage, migration & distributed scheduler."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from frostline.core.config import Settings, get_settings
from frostline.db.models import District, User
from frostline.geospatial.models import Settlement
from frostline.weather import open_meteo
from frostline.weather.models import WeatherSnapshot


def _make_jpeg() -> bytes:
    img = Image.new("RGB", (200, 140), color=(210, 220, 232))
    draw = ImageDraw.Draw(img)
    draw.rectangle([25, 25, 175, 115], fill=(60, 72, 85))
    buf = io.BytesIO()
    exif = img.getexif()
    exif[0x010F] = "PrivatePhoneMake"
    img.save(buf, format="JPEG", quality=86, exif=exif)
    return buf.getvalue()


class _FakeS3Client:
    """In-memory mock matching boto3 S3 PutObject/GetObject/DeleteObject/Presign signatures."""

    def __init__(self, *, fail_get: bool = False) -> None:
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.put_calls: list[dict[str, Any]] = []
        self.fail_get = fail_get

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.put_calls.append(kwargs)
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = {
            "Body": kwargs["Body"],
            "ServerSideEncryption": kwargs.get("ServerSideEncryption"),
            "SSEKMSKeyId": kwargs.get("SSEKMSKeyId"),
            "ContentType": kwargs.get("ContentType"),
            "Metadata": kwargs.get("Metadata", {}),
            "Tagging": kwargs.get("Tagging"),
        }
        return {"ETag": '"fake-etag"'}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if self.fail_get:
            raise RuntimeError("Simulated S3 timeout")
        rec = self.objects.get((Bucket, Key))
        if rec is None:
            from botocore.exceptions import ClientError

            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "The specified key does not exist."}},
                "GetObject",
            )
        return {"Body": io.BytesIO(rec["Body"])}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.objects.pop((Bucket, Key), None)
        return {}

    def generate_presigned_url(
        self,
        ClientMethod: str,
        *,
        Params: dict[str, Any],
        ExpiresIn: int,
    ) -> str:
        assert ClientMethod == "get_object"
        return (
            f"https://{Params['Bucket']}.s3.ap-south-1.amazonaws.com/"
            f"{Params['Key']}?X-Amz-Expires={ExpiresIn}&X-Amz-Signature=test"
        )


@pytest.mark.asyncio
async def test_s3_evidence_storage_enforces_sse_kms_rbac_and_presigned_download(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.vision import storage
    from frostline.vision.models import VisualReport

    fake_s3 = _FakeS3Client()
    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_BACKEND", "s3")
    monkeypatch.setenv("FROSTLINE_MEDIA_S3_BUCKET", "frostline-evidence-prod")
    monkeypatch.setenv(
        "FROSTLINE_MEDIA_S3_KMS_KEY_ID",
        "arn:aws:kms:ap-south-1:123456789012:key/test-evidence-cmk",
    )
    get_settings.cache_clear()
    monkeypatch.setattr(storage, "_create_s3_client", lambda _region: fake_s3)

    try:
        cit_headers = make_auth_headers(seeded_users["citizen"])
        other_cit_headers = make_auth_headers(seeded_users["citizen_other"])
        cmd_headers = make_auth_headers(seeded_users["commander"])

        r_up = await client.post(
            "/api/v1/visual/reports",
            headers={**cit_headers, "Idempotency-Key": str(uuid.uuid4())},
            data={
                "district_code": "IN-HP-LS",
                "settlement_code": "LS-KEYLONG",
                "latitude": "32.5708",
                "longitude": "77.0317",
                "gps_accuracy_m": "8.0",
                "gps_permission_granted": "true",
                "citizen_category": "snow_blocked_road",
            },
            files={"image": ("snow.jpg", _make_jpeg(), "image/jpeg")},
        )
        assert r_up.status_code == 201, r_up.text
        report_id = uuid.UUID(r_up.json()["id"])

        # Verify S3 PutObject enforced SSE-KMS, private upload, no EXIF, and retention tagging
        assert len(fake_s3.put_calls) == 1
        put = fake_s3.put_calls[0]
        assert put["Bucket"] == "frostline-evidence-prod"
        assert put["ServerSideEncryption"] == "aws:kms"
        assert put["SSEKMSKeyId"] == "arn:aws:kms:ap-south-1:123456789012:key/test-evidence-cmk"
        assert "ACL" not in put
        assert put["ContentType"] == "image/jpeg"
        assert b"PrivatePhoneMake" not in put["Body"]

        row = await db_session.get(VisualReport, report_id)
        assert row is not None
        assert row.image_storage_backend == "s3"
        assert row.image_storage_bucket == "frostline-evidence-prod"
        assert row.image_kms_key_id == "arn:aws:kms:ap-south-1:123456789012:key/test-evidence-cmk"

        # Authorized image proxy download works for owner & commander; blocked for other citizen
        assert (
            await client.get(f"/api/v1/visual/reports/{report_id}/image", headers=other_cit_headers)
        ).status_code == 403
        r_img = await client.get(f"/api/v1/visual/reports/{report_id}/image", headers=cmd_headers)
        assert r_img.status_code == 200
        assert r_img.content[:2] == b"\xff\xd8"

        # Authorized short-lived presigned URL works for commander & blocked for other citizen
        assert (
            await client.get(
                f"/api/v1/visual/reports/{report_id}/image?mode=presigned",
                headers=other_cit_headers,
            )
        ).status_code == 403
        r_pre = await client.get(
            f"/api/v1/visual/reports/{report_id}/image?mode=presigned",
            headers=cmd_headers,
        )
        assert r_pre.status_code == 200
        pre_body = r_pre.json()
        assert pre_body["storage_backend"] == "s3"
        assert pre_body["expires_in_seconds"] <= 300
        assert "frostline-evidence-prod.s3.ap-south-1.amazonaws.com" in pre_body["download_url"]

        # Path traversal key must be rejected across local and S3 backends
        from frostline.core.errors import AppError

        with pytest.raises(AppError) as exc_info:
            storage.read_sanitized_image("../secret.jpg", backend="s3")
        assert exc_info.value.code == "invalid_storage_key"

        # S3 outage returns clean 503 media_storage_unavailable (never 500 traceback)
        fake_s3.fail_get = True
        r_err = await client.get(f"/api/v1/visual/reports/{report_id}/image", headers=cmd_headers)
        assert r_err.status_code == 503
        assert r_err.json()["error"]["code"] == "media_storage_unavailable"
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_legacy_local_evidence_stays_readable_and_migrates_safely_to_s3(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    from frostline.vision import storage
    from frostline.vision.models import VisualReport

    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_BACKEND", "local")
    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()

    cit_headers = make_auth_headers(seeded_users["citizen"])
    cmd_headers = make_auth_headers(seeded_users["commander"])

    try:
        r_up = await client.post(
            "/api/v1/visual/reports",
            headers={**cit_headers, "Idempotency-Key": str(uuid.uuid4())},
            data={
                "district_code": "IN-HP-LS",
                "settlement_code": "LS-LOSAR",
                "latitude": "32.4375",
                "longitude": "77.7506",
                "gps_accuracy_m": "10.0",
                "gps_permission_granted": "true",
                "citizen_category": "avalanche_debris",
            },
            files={"image": ("local.jpg", _make_jpeg(), "image/jpeg")},
        )
        assert r_up.status_code == 201
        report_id = uuid.UUID(r_up.json()["id"])

        # Switch active backend to S3: old local row MUST still remain readable!
        fake_s3 = _FakeS3Client()
        monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_BACKEND", "s3")
        monkeypatch.setenv("FROSTLINE_MEDIA_S3_BUCKET", "frostline-evidence-prod")
        monkeypatch.setenv(
            "FROSTLINE_MEDIA_S3_KMS_KEY_ID",
            "arn:aws:kms:ap-south-1:123456789012:key/test-cmk",
        )
        get_settings.cache_clear()
        monkeypatch.setattr(storage, "_create_s3_client", lambda _region: fake_s3)

        r_pre_mig = await client.get(
            f"/api/v1/visual/reports/{report_id}/image", headers=cmd_headers
        )
        assert r_pre_mig.status_code == 200
        assert r_pre_mig.content[:2] == b"\xff\xd8"

        # Migrate local references safely to S3 with SHA-256 verification
        mig_res = await storage.migrate_local_media_to_s3(
            db_session, actor=seeded_users["admin"]
        )
        assert mig_res["migrated"] == 1
        assert mig_res["failed"] == 0

        row = await db_session.get(VisualReport, report_id)
        assert row is not None
        await db_session.refresh(row)
        assert row.image_storage_backend == "s3"
        assert row.image_storage_bucket == "frostline-evidence-prod"

        # Still readable cleanly from S3 after migration
        r_post_mig = await client.get(
            f"/api/v1/visual/reports/{report_id}/image", headers=cmd_headers
        )
        assert r_post_mig.status_code == 200
        assert r_post_mig.content == r_pre_mig.content
    finally:
        get_settings.cache_clear()


def test_production_config_rejects_local_media_and_duplicate_inprocess_scheduler() -> None:
    base_prod = {
        "FROSTLINE_ENV": "production",
        "JWT_SECRET_KEY": "a" * 48,
        "DATABASE_URL": "postgresql+asyncpg://u:real_prod_pw@rds.internal:5432/frostline",
        "DATABASE_URL_SYNC": "postgresql+psycopg://u:real_prod_pw@rds.internal:5432/frostline",
        "CORS_ORIGINS": "https://app.frostline.in",
    }

    # Production must reject local disk evidence storage
    with pytest.raises(ValueError, match="S3"):
        Settings(**base_prod, FROSTLINE_MEDIA_STORAGE_BACKEND="local")

    # Production must reject S3 without KMS key
    with pytest.raises(ValueError, match="KMS"):
        Settings(
            **base_prod,
            FROSTLINE_MEDIA_STORAGE_BACKEND="s3",
            FROSTLINE_MEDIA_S3_BUCKET="frostline-prod-evidence",
            FROSTLINE_MEDIA_S3_KMS_KEY_ID=None,
        )

    # Production must reject in-process duplicate weather scheduler
    with pytest.raises(ValueError, match="scheduler"):
        Settings(
            **base_prod,
            FROSTLINE_MEDIA_STORAGE_BACKEND="s3",
            FROSTLINE_MEDIA_S3_BUCKET="frostline-prod-evidence",
            FROSTLINE_MEDIA_S3_KMS_KEY_ID="arn:aws:kms:ap-south-1:111122223333:key/cmk",
            FROSTLINE_WEATHER_SCHEDULER_ENABLED=True,
            FROSTLINE_SCHEDULER_MODE="inprocess",
        )

    # Valid production config with S3+KMS and external EventBridge Scheduler passes
    ok = Settings(
        **base_prod,
        FROSTLINE_MEDIA_STORAGE_BACKEND="s3",
        FROSTLINE_MEDIA_S3_BUCKET="frostline-prod-evidence",
        FROSTLINE_MEDIA_S3_KMS_KEY_ID="arn:aws:kms:ap-south-1:111122223333:key/cmk",
        FROSTLINE_WEATHER_SCHEDULER_ENABLED=False,
        FROSTLINE_SCHEDULER_MODE="external",
    )
    assert ok.media_storage_backend == "s3"
    assert ok.scheduler_mode == "external"


@pytest.mark.asyncio
async def test_multi_district_scheduler_advisory_lock_dedupe_and_stale_detection(
    client: AsyncClient,
    db_session: AsyncSession,
    test_engine,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.events.models import DomainOutboxEvent
    from frostline.weather.service import (
        district_weather_lock_id,
        sync_all_active_districts_weather,
    )

    # Activate Chamoli (IN-UK-CH) with one settlement so multi-district sync is genuinely tested
    chamoli = await db_session.get(District, "IN-UK-CH")
    assert chamoli is not None
    chamoli.is_active = True
    ch_settlement = await db_session.get(Settlement, "CH-JOSHIMATH")
    if ch_settlement is None:
        db_session.add(
            Settlement(
                code="CH-JOSHIMATH",
                district_code="IN-UK-CH",
                name="Joshimath",
                valley="Alaknanda",
                settlement_type="town",
                latitude=30.5506,
                longitude=79.5660,
                elevation_m=1875,
                geom="SRID=4326;POINT(79.5660 30.5506)",
                provenance="verified",
                source="Survey of India reference",
            )
        )
    # Seed an expired weather snapshot to verify stale-data detection emits event
    old_ts = datetime.now(UTC) - timedelta(hours=10)
    db_session.add(
        WeatherSnapshot(
            district_code="IN-HP-LS",
            settlement_code="LS-KEYLONG",
            provider="open-meteo",
            provenance="live",
            observation_type="model_forecast",
            forecast_horizon_hours=72,
            temperature_c=-8.0,
            valid_at=old_ts,
            fetched_at=old_ts,
            expires_at=old_ts + timedelta(hours=1),
            raw_metadata={},
        )
    )
    await db_session.commit()

    fetch_calls: list[tuple[float, float]] = []

    async def _fake_fetch(lat: float, lon: float, *, elevation_m: int | None = None):
        fetch_calls.append((lat, lon))
        return {
            "elevation": elevation_m or 3000,
            "current": {
                "time": datetime.now(UTC).isoformat(),
                "temperature_2m": -6.5,
                "apparent_temperature": -11.0,
                "precipitation": 0.4,
                "snowfall": 1.2,
                "wind_speed_10m": 18.0,
                "wind_gusts_10m": 32.0,
            },
            "hourly": {
                "time": [datetime.now(UTC).isoformat()],
                "temperature_2m": [-9.0],
                "snowfall": [2.5],
                "snow_depth": [0.4],
                "freezing_level_height": [3400.0],
            },
        }

    monkeypatch.setattr(open_meteo, "fetch_open_meteo_forecast", _fake_fetch)

    # 1. Advisory lock test: hold IN-HP-LS lock on a second DB connection -> IN-HP-LS skipped!
    sf = async_sessionmaker(test_engine, expire_on_commit=False)
    lock_id = district_weather_lock_id("IN-HP-LS")

    async with sf() as locker:
        acquired = (
            await locker.execute(
                text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": lock_id}
            )
        ).scalar_one()
        assert acquired is True

        summary_locked = await sync_all_active_districts_weather(db_session)
        by_dist = {d.district_code: d for d in summary_locked.districts}
        assert by_dist["IN-HP-LS"].skipped_locked is True
        assert by_dist["IN-HP-LS"].synced_count == 0
        # IN-UK-CH was NOT locked, so it synced cleanly!
        assert by_dist["IN-UK-CH"].skipped_locked is False
        assert by_dist["IN-UK-CH"].synced_count == 1
        # Stale weather was detected on locked/unsynced IN-HP-LS
        assert by_dist["IN-HP-LS"].stale_settlements_count >= 1
        await locker.rollback()

    # 2. Scheduled-sync endpoint RBAC & shared token auth (for EventBridge Scheduler)
    monkeypatch.setenv("FROSTLINE_SCHEDULER_SHARED_TOKEN", "eb-sched-secret-token-2026")
    get_settings.cache_clear()
    try:
        cit_headers = make_auth_headers(seeded_users["citizen"])
        cmd_headers = make_auth_headers(seeded_users["commander"])
        admin_headers = make_auth_headers(seeded_users["admin"])

        assert (
            await client.post("/api/v1/weather/scheduled-sync", headers=cit_headers)
        ).status_code == 403
        assert (
            await client.post("/api/v1/weather/scheduled-sync", headers=cmd_headers)
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/weather/scheduled-sync",
                headers={"X-Frostline-Scheduler-Token": "wrong-token"},
            )
        ).status_code == 401

        # Valid scheduler token succeeds across ALL active districts
        r_eb = await client.post(
            "/api/v1/weather/scheduled-sync",
            headers={"X-Frostline-Scheduler-Token": "eb-sched-secret-token-2026"},
        )
        assert r_eb.status_code == 200, r_eb.text
        eb_body = r_eb.json()
        dist_codes = {d["district_code"] for d in eb_body["districts"]}
        assert {"IN-HP-LS", "IN-UK-CH"}.issubset(dist_codes)

        # Admin JWT also allowed
        r_adm = await client.post("/api/v1/weather/scheduled-sync", headers=admin_headers)
        assert r_adm.status_code == 200

        # Confirm stale detection outbox event was persisted
        from sqlalchemy import select

        stale_evts = (
            await db_session.execute(
                select(DomainOutboxEvent).where(
                    DomainOutboxEvent.event_type == "weather.stale_detected"
                )
            )
        ).scalars().all()
        assert len(stale_evts) >= 1
    finally:
        get_settings.cache_clear()
        chamoli_reset = await db_session.get(District, "IN-UK-CH")
        if chamoli_reset is not None:
            chamoli_reset.is_active = False
            await db_session.commit()
