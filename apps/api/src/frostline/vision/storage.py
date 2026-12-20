"""Secure image validation, EXIF/PII scrubbing, perceptual dHash, and local/S3 KMS storage."""

from __future__ import annotations

import hashlib
import io
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import status
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import User
from frostline.vision.models import VisualReport

logger = logging.getLogger(__name__)

# Hard decompression-bomb cap (~16 megapixels) before decoding untrusted uploads.
Image.MAX_IMAGE_PIXELS = 16_000_000

ALLOWED_MIME_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_DIMENSION_PX = 1600
JPEG_QUALITY = 82
_SAFE_STORAGE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_\-.]{1,250}$")


@dataclass(frozen=True)
class SanitizedImage:
    jpeg_bytes: bytes
    sha256: str
    dhash: str
    width: int
    height: int
    size_bytes: int
    mime_type: str = "image/jpeg"


@dataclass(frozen=True)
class StoredMediaReference:
    backend: str
    key: str
    bucket: str | None = None
    kms_key_id: str | None = None


def compute_dhash(img: Image.Image) -> str:
    """Compute a 64-bit difference hash (dHash) for near-duplicate visual similarity checks."""
    gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    getter = getattr(gray, "get_flattened_data", gray.getdata)
    pixels = list(getter())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def dhash_hamming_distance(hash_a: str, hash_b: str) -> int:
    try:
        return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()
    except ValueError:
        return 64


def validate_and_sanitize_image(
    raw_bytes: bytes,
    *,
    content_type: str | None,
    max_bytes: int | None = None,
) -> SanitizedImage:
    """Validate untrusted upload, strip EXIF/PII metadata, compress to safe JPEG, compute hashes."""
    settings = get_settings()
    limit = max_bytes if max_bytes is not None else settings.media_max_upload_bytes

    if not raw_bytes:
        raise AppError(
            code="empty_image_upload",
            message="Uploaded image file is empty.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if len(raw_bytes) > limit:
        raise AppError(
            code="image_too_large",
            message=f"Image exceeds maximum allowed upload size of {limit // (1024 * 1024)} MB.",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    if content_type and content_type.lower().split(";")[0].strip() not in ALLOWED_MIME_TYPES:
        raise AppError(
            code="unsupported_image_type",
            message="Only JPEG, PNG, and WebP photographs are supported.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )

    # First pass: structural verification & format allow-list check
    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_PIL_FORMATS:
                raise AppError(
                    code="invalid_image_format",
                    message="Uploaded file is not a valid JPEG, PNG, or WebP image.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            probe.verify()
    except AppError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise AppError(
            code="malicious_or_corrupt_image",
            message="Uploaded file failed image integrity validation and was rejected.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from exc

    # Second pass: full pixel decode, EXIF transpose (respecting orientation), then EXIF strip
    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            oriented = ImageOps.exif_transpose(opened)
            rgb = oriented.convert("RGB")
            if rgb.width < 32 or rgb.height < 32:
                raise AppError(
                    code="image_too_small",
                    message="Photograph resolution is too small for visual hazard assessment.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            rgb.thumbnail((MAX_DIMENSION_PX, MAX_DIMENSION_PX), Image.Resampling.LANCZOS)
            dhash = compute_dhash(rgb)

            # Re-encode cleanly into a fresh JPEG buffer with zero EXIF/IPTC/XMP blocks
            out = io.BytesIO()
            rgb.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            jpeg_bytes = out.getvalue()
            width, height = rgb.size
    except AppError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise AppError(
            code="image_decode_failed",
            message="Unable to safely decode uploaded photograph.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from exc

    return SanitizedImage(
        jpeg_bytes=jpeg_bytes,
        sha256=hashlib.sha256(jpeg_bytes).hexdigest(),
        dhash=dhash,
        width=width,
        height=height,
        size_bytes=len(jpeg_bytes),
    )


def _validate_storage_key(storage_key: str) -> str:
    """Reject traversal, null bytes, backslashes, or leading slashes across local and S3."""
    if (
        not storage_key
        or ".." in storage_key
        or "\\" in storage_key
        or storage_key.startswith("/")
        or not _SAFE_STORAGE_KEY_RE.match(storage_key)
    ):
        raise AppError(
            code="invalid_storage_key",
            message="Invalid evidence storage key.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return storage_key


def _resolve_media_root() -> Path:
    root = Path(get_settings().media_storage_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _create_s3_client(region_name: str) -> Any:
    settings = get_settings()
    kwargs: dict[str, Any] = {"region_name": region_name}
    if settings.aws_endpoint_url:
        kwargs["endpoint_url"] = settings.aws_endpoint_url
        # LocalStack and S3-compatible local gateways reliably require path-style addressing
        kwargs["config"] = BotoConfig(s3={"addressing_style": "path"})
    return boto3.client("s3", **kwargs)


def _put_s3_object(
    *,
    bucket: str,
    key: str,
    jpeg_bytes: bytes,
    district_code: str,
    report_id: uuid.UUID,
    sha256: str,
    kms_key_id: str | None,
    retention_days: int,
    region_name: str,
) -> None:
    s3 = _create_s3_client(region_name)
    put_kwargs: dict[str, Any] = {
        "Bucket": bucket,
        "Key": key,
        "Body": jpeg_bytes,
        "ContentType": "image/jpeg",
        "Metadata": {
            "sha256": sha256,
            "district": district_code,
            "report_id": str(report_id),
        },
        "Tagging": f"frostline-retention={retention_days}d",
    }
    if kms_key_id:
        put_kwargs["ServerSideEncryption"] = "aws:kms"
        put_kwargs["SSEKMSKeyId"] = kms_key_id
    else:
        put_kwargs["ServerSideEncryption"] = "AES256"

    try:
        s3.put_object(**put_kwargs)
    except (ClientError, BotoCoreError, Exception) as exc:  # noqa: BLE001
        logger.exception("Failed to upload sanitized evidence to S3 bucket=%s key=%s", bucket, key)
        raise AppError(
            code="media_storage_unavailable",
            message="Private evidence storage is temporarily unavailable; please retry.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc


def save_sanitized_media(
    district_code: str,
    report_id: uuid.UUID,
    jpeg_bytes: bytes,
    *,
    sha256: str | None = None,
) -> StoredMediaReference:
    """Persist sanitized JPEG to configured backend (private S3 SSE-KMS in prod, local in dev)."""
    settings = get_settings()
    safe_district = "".join(c for c in district_code if c.isalnum() or c in "-_")
    digest = sha256 or hashlib.sha256(jpeg_bytes).hexdigest()

    if settings.media_storage_backend == "s3":
        if not settings.media_s3_bucket:
            raise AppError(
                code="media_storage_misconfigured",
                message="S3 media storage backend is enabled without FROSTLINE_MEDIA_S3_BUCKET.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        prefix = settings.media_s3_prefix.strip("/")
        key = _validate_storage_key(
            f"{prefix}/{safe_district}/{report_id}.jpg"
            if prefix
            else f"{safe_district}/{report_id}.jpg"
        )
        _put_s3_object(
            bucket=settings.media_s3_bucket,
            key=key,
            jpeg_bytes=jpeg_bytes,
            district_code=safe_district,
            report_id=report_id,
            sha256=digest,
            kms_key_id=settings.media_s3_kms_key_id,
            retention_days=settings.media_retention_days,
            region_name=settings.aws_region,
        )
        return StoredMediaReference(
            backend="s3",
            key=key,
            bucket=settings.media_s3_bucket,
            kms_key_id=settings.media_s3_kms_key_id,
        )

    rel_key = _validate_storage_key(f"{safe_district}/{report_id}.jpg")
    root = _resolve_media_root()
    target = (root / rel_key).resolve()
    if root not in target.parents:
        raise AppError(
            code="invalid_storage_path",
            message="Resolved image path escaped media root.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(jpeg_bytes)
    return StoredMediaReference(backend="local", key=rel_key)


def save_sanitized_image(district_code: str, report_id: uuid.UUID, jpeg_bytes: bytes) -> str:
    """Backward-compatible helper returning only the storage key."""
    return save_sanitized_media(district_code, report_id, jpeg_bytes).key


def read_sanitized_image(
    storage_key: str,
    *,
    backend: str = "local",
    bucket: str | None = None,
) -> bytes:
    """Read sanitized JPEG bytes safely from local disk or private S3 with traversal protection."""
    safe_key = _validate_storage_key(storage_key)
    settings = get_settings()

    if backend == "s3":
        resolved_bucket = bucket or settings.media_s3_bucket
        if not resolved_bucket:
            raise AppError(
                code="media_storage_unavailable",
                message="Evidence S3 bucket configuration is unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        s3 = _create_s3_client(settings.aws_region)
        try:
            obj = s3.get_object(Bucket=resolved_bucket, Key=safe_key)
            return bytes(obj["Body"].read())
        except ClientError as exc:
            err_code = str(exc.response.get("Error", {}).get("Code", ""))
            if err_code in {"NoSuchKey", "404", "NotFound"}:
                raise AppError(
                    code="image_not_found",
                    message="Stored incident image is unavailable or expired.",
                    status_code=status.HTTP_404_NOT_FOUND,
                ) from exc
            logger.exception("S3 GetObject failed for bucket=%s key=%s", resolved_bucket, safe_key)
            raise AppError(
                code="media_storage_unavailable",
                message="Private evidence storage is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            ) from exc
        except (BotoCoreError, Exception) as exc:  # noqa: BLE001
            logger.exception("S3 read error for bucket=%s key=%s", resolved_bucket, safe_key)
            raise AppError(
                code="media_storage_unavailable",
                message="Private evidence storage is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            ) from exc

    root = _resolve_media_root()
    target = (root / safe_key).resolve()
    if root not in target.parents or not target.is_file():
        raise AppError(
            code="image_not_found",
            message="Stored incident image is unavailable or expired.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return target.read_bytes()


def generate_presigned_image_url(
    storage_key: str,
    *,
    bucket: str | None = None,
    expires_in_seconds: int | None = None,
) -> tuple[str, int]:
    """Generate a short-lived private S3 presigned GET URL strictly after RBAC authorization."""
    safe_key = _validate_storage_key(storage_key)
    settings = get_settings()
    resolved_bucket = bucket or settings.media_s3_bucket
    if not resolved_bucket:
        raise AppError(
            code="media_storage_unavailable",
            message="Evidence S3 bucket configuration is unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    ttl = min(
        300,
        max(30, expires_in_seconds or settings.media_presigned_url_ttl_seconds),
    )
    s3 = _create_s3_client(settings.aws_region)
    try:
        url = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": resolved_bucket, "Key": safe_key},
            ExpiresIn=ttl,
        )
        return str(url), ttl
    except (ClientError, BotoCoreError, Exception) as exc:  # noqa: BLE001
        logger.exception("S3 presign failed for bucket=%s key=%s", resolved_bucket, safe_key)
        raise AppError(
            code="media_storage_unavailable",
            message="Unable to generate authorized download URL.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc


def delete_sanitized_image(
    storage_key: str,
    *,
    backend: str = "local",
    bucket: str | None = None,
) -> None:
    """Best-effort cleanup of a sanitized JPEG (e.g., on rolled-back idempotency race)."""
    try:
        safe_key = _validate_storage_key(storage_key)
    except AppError:
        return

    settings = get_settings()
    if backend == "s3":
        resolved_bucket = bucket or settings.media_s3_bucket
        if not resolved_bucket:
            return
        try:
            s3 = _create_s3_client(settings.aws_region)
            s3.delete_object(Bucket=resolved_bucket, Key=safe_key)
        except Exception:  # noqa: BLE001
            logger.warning("Best-effort S3 cleanup failed for key=%s", safe_key)
        return

    root = _resolve_media_root()
    target = (root / safe_key).resolve()
    if root in target.parents and target.is_file():
        target.unlink(missing_ok=True)


async def migrate_local_media_to_s3(
    session: AsyncSession,
    *,
    actor: User | None = None,
    batch_size: int = 100,
    delete_local_after_verify: bool = False,
) -> dict[str, int]:
    """Safely migrate existing local visual_reports evidence to private S3 (SSE-KMS)."""
    settings = get_settings()
    if not settings.media_s3_bucket:
        raise AppError(
            code="media_storage_misconfigured",
            message="FROSTLINE_MEDIA_S3_BUCKET must be configured before migrating local media.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    rows = (
        await session.execute(
            select(VisualReport)
            .where(VisualReport.image_storage_backend == "local")
            .order_by(VisualReport.created_at.asc())
            .limit(batch_size)
        )
    ).scalars().all()

    migrated = 0
    failed = 0
    prefix = settings.media_s3_prefix.strip("/")

    for rep in rows:
        try:
            local_bytes = read_sanitized_image(rep.image_storage_key, backend="local")
            actual_sha = hashlib.sha256(local_bytes).hexdigest()
            if actual_sha != rep.image_sha256:
                logger.error(
                    "Skipping migration for report %s due to SHA-256 mismatch", rep.id
                )
                failed += 1
                continue

            safe_district = "".join(c for c in rep.district_code if c.isalnum() or c in "-_")
            s3_key = _validate_storage_key(
                f"{prefix}/{safe_district}/{rep.id}.jpg"
                if prefix
                else f"{safe_district}/{rep.id}.jpg"
            )
            _put_s3_object(
                bucket=settings.media_s3_bucket,
                key=s3_key,
                jpeg_bytes=local_bytes,
                district_code=safe_district,
                report_id=rep.id,
                sha256=actual_sha,
                kms_key_id=settings.media_s3_kms_key_id,
                retention_days=settings.media_retention_days,
                region_name=settings.aws_region,
            )
            old_local_key = rep.image_storage_key
            rep.image_storage_backend = "s3"
            rep.image_storage_bucket = settings.media_s3_bucket
            rep.image_kms_key_id = settings.media_s3_kms_key_id
            rep.image_storage_key = s3_key
            migrated += 1

            if delete_local_after_verify:
                delete_sanitized_image(old_local_key, backend="local")
        except Exception:  # noqa: BLE001
            logger.exception("Failed migrating local media for visual_report=%s", rep.id)
            failed += 1

    if migrated > 0:
        await append_audit_record(
            session,
            actor_user_id=actor.id if actor else None,
            actor_role=actor.role_enum.value if actor else "migration_worker",
            action="vision.media_migrated_to_s3",
            resource_type="visual_media_storage",
            resource_id=settings.media_s3_bucket,
            district_code=None,
            provenance=DataProvenance.VERIFIED,
            payload={"migrated": migrated, "failed": failed},
        )
        await session.commit()

    return {"scanned": len(rows), "migrated": migrated, "failed": failed}
