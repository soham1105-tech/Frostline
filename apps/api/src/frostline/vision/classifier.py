"""Replaceable Computer Vision Classifier Providers with honest abstention & zero fabrication."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from abc import ABC, abstractmethod
from datetime import UTC, datetime

import boto3
import httpx
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

from frostline.agent.provider import has_aws_credentials
from frostline.core.config import get_settings
from frostline.vision.models import InferenceStatus, VisualIncidentCategory
from frostline.vision.schemas import SecondaryCategoryScore, VisionClassificationResult

logger = logging.getLogger(__name__)

VALID_CATEGORY_VALUES = [c.value for c in VisualIncidentCategory]

VISION_CLASSIFICATION_PROMPT = (
    "You are a Himalayan winter disaster visual triage classifier.\n"
    "Inspect ONLY the provided photograph and classify the visible physical hazard into EXACTLY "
    "one of these canonical classes:\n"
    "- snow_blocked_road (snowdrifts, snow wall, or buried highway blocking vehicle passage)\n"
    "- landslide_rockfall (boulders, talus, slope collapse, or mud/rock debris on road/slope)\n"
    "- avalanche_debris (large snow-avalanche crown, fracture, runout pile, or debris flow)\n"
    "- damaged_bridge_infrastructure (cracked/collapsed bridge, washed-out culvert, downed tower)\n"
    "- flooding (overflowing river/nallah, glacial/meltwater inundation, submerged road)\n"
    "- fire_smoke (visible flames, structural fire, or dense smoke plume)\n"
    "- damaged_water_infrastructure (burst water pipe, frozen/shattered tank or intake channel)\n"
    "- other_unknown (ambiguous, blurry, dark, indoor, normal scenery, or unclassifiable)\n\n"
    "RULES:\n"
    "1. Do NOT guess when image quality is poor, occluded, or ambiguous — set category to "
    "`other_unknown`, confidence <= 0.40, and explain uncertainty.\n"
    "2. Distinguish normal winter snow on mountainsides from snow actively blocking a road.\n"
    "3. Return STRICT JSON ONLY (no markdown fences) matching:\n"
    '{"predicted_category": "<class>", "confidence": 0.0, '
    '"secondary_categories": [{"category": "<class>", "confidence": 0.0}], '
    '"visual_evidence": ["short objective visual indicator"], '
    '"uncertainty_reason": null}'
)


def _normalize_category(raw: str | None) -> VisualIncidentCategory:
    if not raw:
        return VisualIncidentCategory.OTHER_UNKNOWN
    try:
        return VisualIncidentCategory(raw.strip().lower())
    except ValueError:
        return VisualIncidentCategory.OTHER_UNKNOWN


def _apply_abstention_policy(
    *,
    predicted: VisualIncidentCategory,
    confidence: float,
    secondary: list[SecondaryCategoryScore],
    evidence: list[str],
    uncertainty_reason: str | None,
    model_name: str,
    model_version: str,
    threshold: float,
) -> VisionClassificationResult:
    clamped_conf = round(max(0.0, min(1.0, float(confidence))), 3)
    abstained = (
        predicted == VisualIncidentCategory.OTHER_UNKNOWN or clamped_conf < threshold
    )
    final_status = InferenceStatus.ABSTAINED if abstained else InferenceStatus.COMPLETED
    reason = uncertainty_reason
    if abstained and not reason:
        reason = (
            f"Prediction confidence ({clamped_conf:.2f}) fell below abstention threshold "
            f"({threshold:.2f}) or scene was ambiguous; manual responder inspection required."
        )
    return VisionClassificationResult(
        inference_status=final_status,
        predicted_category=predicted,
        confidence=clamped_conf,
        secondary_categories=secondary[:3],
        visual_evidence=[str(item)[:180] for item in evidence[:6]],
        model_name=model_name,
        model_version=model_version,
        inferred_at=datetime.now(UTC),
        abstained=abstained,
        uncertainty_reason=reason,
        is_validated_himalayan_classifier=False,
    )


class VisionClassifierProvider(ABC):
    provider_id: str
    model_name: str
    model_version: str

    @abstractmethod
    async def classify(self, jpeg_bytes: bytes) -> VisionClassificationResult:
        """Classify a sanitized JPEG photograph into the canonical 8-class taxonomy."""


class UnconfiguredVisionProvider(VisionClassifierProvider):
    """Honest fallback when no Bedrock credentials or local CV endpoint are configured."""

    provider_id = "unconfigured"
    model_name = "none (unconfigured)"
    model_version = "0.0.0"

    async def classify(self, jpeg_bytes: bytes) -> VisionClassificationResult:
        _ = jpeg_bytes
        return VisionClassificationResult(
            inference_status=InferenceStatus.UNCONFIGURED,
            predicted_category=VisualIncidentCategory.OTHER_UNKNOWN,
            confidence=0.0,
            secondary_categories=[],
            visual_evidence=[],
            model_name=self.model_name,
            model_version=self.model_version,
            inferred_at=datetime.now(UTC),
            abstained=True,
            uncertainty_reason=(
                "No vision model credentials (AWS Bedrock) or self-hosted ONNX endpoint "
                "configured. Photograph stored safely for human responder verification."
            ),
            is_validated_himalayan_classifier=False,
        )


class BedrockVisionProvider(VisionClassifierProvider):
    """Amazon Bedrock Converse multimodal vision classifier (ap-south-1)."""

    provider_id = "bedrock_vision"

    def __init__(self, *, aws_region: str, model_id: str, timeout_s: float, threshold: float):
        self.aws_region = aws_region
        self.model_name = f"amazon-bedrock:{model_id}"
        self.model_version = "converse-v1"
        self.model_id = model_id
        self.timeout_s = timeout_s
        self.threshold = threshold

    def _invoke_sync(self, jpeg_bytes: bytes) -> dict:
        client = boto3.client("bedrock-runtime", region_name=self.aws_region)
        return client.converse(
            modelId=self.model_id,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": "jpeg", "source": {"bytes": jpeg_bytes}}},
                        {"text": VISION_CLASSIFICATION_PROMPT},
                    ],
                }
            ],
            inferenceConfig={"maxTokens": 400, "temperature": 0.0},
        )

    async def classify(self, jpeg_bytes: bytes) -> VisionClassificationResult:
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(self._invoke_sync, jpeg_bytes),
                timeout=self.timeout_s,
            )
            blocks = response.get("output", {}).get("message", {}).get("content", [])
            raw_text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict)).strip()
            # Strip optional markdown code fences if returned
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").removeprefix("json").strip()
            parsed = json.loads(raw_text)
        except (
            TimeoutError,
            NoCredentialsError,
            ClientError,
            BotoCoreError,
            ValueError,
            KeyError,
        ) as exc:
            logger.warning("Bedrock vision classification failed: %s", type(exc).__name__)
            return VisionClassificationResult(
                inference_status=InferenceStatus.FAILED,
                predicted_category=VisualIncidentCategory.OTHER_UNKNOWN,
                confidence=0.0,
                secondary_categories=[],
                visual_evidence=[],
                model_name=self.model_name,
                model_version=self.model_version,
                inferred_at=datetime.now(UTC),
                abstained=True,
                uncertainty_reason=(
                    f"Vision inference failed ({type(exc).__name__}); "
                    "manual responder visual inspection required."
                ),
                is_validated_himalayan_classifier=False,
            )

        predicted = _normalize_category(parsed.get("predicted_category"))
        secondary = [
            SecondaryCategoryScore(
                category=_normalize_category(item.get("category")),
                confidence=round(max(0.0, min(1.0, float(item.get("confidence", 0.0)))), 3),
            )
            for item in parsed.get("secondary_categories", [])
            if isinstance(item, dict)
        ]
        return _apply_abstention_policy(
            predicted=predicted,
            confidence=float(parsed.get("confidence", 0.0)),
            secondary=secondary,
            evidence=list(parsed.get("visual_evidence", [])),
            uncertainty_reason=parsed.get("uncertainty_reason"),
            model_name=self.model_name,
            model_version=self.model_version,
            threshold=self.threshold,
        )


class RemoteHttpVisionProvider(VisionClassifierProvider):
    """Drop-in HTTP adapter for self-hosted ONNX / SigLIP / fine-tuned Himalayan ConvNeXt models."""

    provider_id = "http_onnx"

    def __init__(self, *, endpoint_url: str, timeout_s: float, threshold: float):
        self.endpoint_url = endpoint_url
        self.timeout_s = timeout_s
        self.threshold = threshold
        self.model_name = f"http-vision:{endpoint_url}"
        self.model_version = "external-v1"

    async def classify(self, jpeg_bytes: bytes) -> VisionClassificationResult:
        payload = {"image_base64": base64.b64encode(jpeg_bytes).decode("ascii")}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                res = await client.post(self.endpoint_url, json=payload)
                res.raise_for_status()
                parsed = res.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Remote HTTP vision classifier failed: %s", type(exc).__name__)
            return VisionClassificationResult(
                inference_status=InferenceStatus.FAILED,
                predicted_category=VisualIncidentCategory.OTHER_UNKNOWN,
                confidence=0.0,
                secondary_categories=[],
                visual_evidence=[],
                model_name=self.model_name,
                model_version=self.model_version,
                inferred_at=datetime.now(UTC),
                abstained=True,
                uncertainty_reason=(
                    f"Self-hosted vision service unavailable ({type(exc).__name__}); "
                    "manual responder visual inspection required."
                ),
                is_validated_himalayan_classifier=False,
            )

        predicted = _normalize_category(parsed.get("predicted_category"))
        secondary = [
            SecondaryCategoryScore(
                category=_normalize_category(item.get("category")),
                confidence=round(max(0.0, min(1.0, float(item.get("confidence", 0.0)))), 3),
            )
            for item in parsed.get("secondary_categories", [])
            if isinstance(item, dict)
        ]
        return _apply_abstention_policy(
            predicted=predicted,
            confidence=float(parsed.get("confidence", 0.0)),
            secondary=secondary,
            evidence=list(parsed.get("visual_evidence", [])),
            uncertainty_reason=parsed.get("uncertainty_reason"),
            model_name=str(parsed.get("model_name") or self.model_name),
            model_version=str(parsed.get("model_version") or self.model_version),
            threshold=self.threshold,
        )


def resolve_vision_provider() -> VisionClassifierProvider:
    """Resolve the active replaceable vision classifier cleanly from runtime configuration."""
    settings = get_settings()
    mode = settings.vision_provider.strip().lower()
    threshold = settings.vision_confidence_abstention_threshold

    if mode == "http_onnx" and settings.vision_endpoint_url:
        return RemoteHttpVisionProvider(
            endpoint_url=settings.vision_endpoint_url,
            timeout_s=settings.vision_timeout_seconds,
            threshold=threshold,
        )
    if mode == "bedrock_vision" and has_aws_credentials(settings.aws_region):
        return BedrockVisionProvider(
            aws_region=settings.aws_region,
            model_id=settings.vision_bedrock_model_id,
            timeout_s=settings.vision_timeout_seconds,
            threshold=threshold,
        )
    if mode == "auto":
        if settings.vision_endpoint_url:
            return RemoteHttpVisionProvider(
                endpoint_url=settings.vision_endpoint_url,
                timeout_s=settings.vision_timeout_seconds,
                threshold=threshold,
            )
        if has_aws_credentials(settings.aws_region):
            return BedrockVisionProvider(
                aws_region=settings.aws_region,
                model_id=settings.vision_bedrock_model_id,
                timeout_s=settings.vision_timeout_seconds,
                threshold=threshold,
            )
    return UnconfiguredVisionProvider()
