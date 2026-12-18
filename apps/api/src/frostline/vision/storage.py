"""Secure image validation, EXIF/PII scrubbing, perceptual dHash, and private file storage."""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import status
from PIL import Image, ImageOps, UnidentifiedImageError

from frostline.core.config import get_settings
from frostline.core.errors import AppError

# Hard decompression-bomb cap (~16 megapixels) before decoding untrusted uploads.
Image.MAX_IMAGE_PIXELS = 16_000_000

ALLOWED_MIME_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_DIMENSION_PX = 1600
JPEG_QUALITY = 82


@dataclass(frozen=True)
class SanitizedImage:
    jpeg_bytes: bytes
    sha256: str
    dhash: str
    width: int
    height: int
    size_bytes: int
    mime_type: str = "image/jpeg"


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


def _resolve_media_root() -> Path:
    root = Path(get_settings().media_storage_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_sanitized_image(district_code: str, report_id: uuid.UUID, jpeg_bytes: bytes) -> str:
    """Persist sanitized JPEG outside public webroot; returns safe relative storage key."""
    safe_district = "".join(c for c in district_code if c.isalnum() or c in "-_")
    rel_key = f"{safe_district}/{report_id}.jpg"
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
    return rel_key


def read_sanitized_image(storage_key: str) -> bytes:
    """Read sanitized JPEG bytes safely with path-traversal protection."""
    root = _resolve_media_root()
    target = (root / storage_key).resolve()
    if root not in target.parents or not target.is_file():
        raise AppError(
            code="image_not_found",
            message="Stored incident image is unavailable or expired.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return target.read_bytes()
