"""Comprehensive TDD tests for FROSTLINE Visual Emergency Intelligence."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw

from frostline.vision import classifier
from frostline.vision.models import InferenceStatus, VisualIncidentCategory
from frostline.vision.schemas import SecondaryCategoryScore, VisionClassificationResult


def _make_test_jpeg(
    *,
    width: int = 240,
    height: int = 180,
    pattern: str = "stripes",
    with_exif: bool = True,
) -> bytes:
    """Create distinct synthetic geometric test JPEGs for pixel-level validation & dHash tests."""
    img = Image.new("RGB", (width, height), color=(230, 235, 240))
    draw = ImageDraw.Draw(img)
    if pattern == "stripes":
        for x in range(0, width, 24):
            draw.rectangle([x, 0, x + 12, height], fill=(40, 50, 60))
    elif pattern == "diagonal":
        for i in range(-height, width, 20):
            draw.line([(i, 0), (i + height, height)], fill=(180, 60, 40), width=8)
    else:
        draw.ellipse([20, 20, width - 20, height - 20], fill=(90, 120, 70))
        draw.rectangle([0, height // 2, width, height], fill=(20, 30, 40))

    buf = io.BytesIO()
    if with_exif:
        exif = img.getexif()
        exif[0x010F] = "SecretCameraMake"
        exif[0x0110] = "DeviceSerial-9999"
        img.save(buf, format="JPEG", quality=88, exif=exif)
    else:
        img.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


class _FixedVisionProvider(classifier.VisionClassifierProvider):
    provider_id = "test_stub"
    model_name = "test-vision-bench"
    model_version = "0.1-test"

    def __init__(self, result: VisionClassificationResult) -> None:
        self._result = result

    async def classify(self, jpeg_bytes: bytes) -> VisionClassificationResult:
        assert len(jpeg_bytes) > 100
        return self._result


@pytest.mark.asyncio
async def test_visual_status_reports_unconfigured_honestly_and_validates_malicious_files(
    client: AsyncClient,
    seeded_users,
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    from frostline.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(classifier, "has_aws_credentials", lambda _r: False)

    cit_headers = make_auth_headers(seeded_users["citizen"])
    st = await client.get("/api/v1/visual/status", headers=cit_headers)
    assert st.status_code == 200
    body = st.json()
    assert body["status"] == "unconfigured"
    assert len(body["taxonomy"]) == 8
    assert abs(sum(body["criticality_weights"].values()) - 1.0) < 1e-6

    # Reject SVG/XSS script disguised as upload
    svg_res = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("evil.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.435",
            "longitude": "77.752",
            "gps_permission_granted": "true",
        },
        headers=cit_headers,
    )
    assert svg_res.status_code == 415

    # Reject corrupt/polyglot binary disguised as image/jpeg
    bad_jpg = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("fake.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.435",
            "longitude": "77.752",
            "gps_permission_granted": "true",
        },
        headers=cit_headers,
    )
    assert bad_jpg.status_code == 422

    # Reject submission without explicit GPS permission
    no_gps = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("ok.jpg", _make_test_jpeg(), "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.435",
            "longitude": "77.752",
            "gps_permission_granted": "false",
        },
        headers=cit_headers,
    )
    assert no_gps.status_code == 422
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_visual_unconfigured_and_uncertain_predictions_exif_strip_and_inaccurate_gps(
    client: AsyncClient,
    seeded_users,
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    from frostline.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(classifier, "has_aws_credentials", lambda _r: False)

    cit_headers = make_auth_headers(seeded_users["citizen"])
    other_headers = make_auth_headers(seeded_users["citizen_other"])
    resp_headers = make_auth_headers(seeded_users["field_responder"])

    # Submit valid JPEG with EXIF tags and poor GPS accuracy (±600m) when CV is unconfigured
    idem_key = f"vis-offline-{uuid.uuid4()}"
    res = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("kunzum.jpg", _make_test_jpeg(with_exif=True), "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.400",
            "longitude": "77.638",
            "gps_accuracy_m": "600",
            "gps_permission_granted": "true",
            "citizen_category": "snow_blocked_road",
            "citizen_description": "Deep snow wall blocking Kunzum road.",
        },
        headers={**cit_headers, "Idempotency-Key": idem_key},
    )
    assert res.status_code == 201
    rep = res.json()
    assert rep["classification"]["inference_status"] == "unconfigured"
    assert rep["classification"]["abstained"] is True
    assert rep["verification_status"] == "unverified"
    assert rep["provenance"] == "estimated"
    assert rep["criticality"]["provisional_decision_support"] is True
    assert rep["criticality"]["clinically_validated"] is False
    assert "verified_settlement_demographics" in rep["criticality"]["missing_inputs"]
    assert any(
        "Low GPS accuracy" in lim for lim in rep["geospatial_assessment"]["data_limitations"]
    )

    # Idempotent offline replay must return 200 with exact same ID
    replay = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("kunzum.jpg", _make_test_jpeg(with_exif=True), "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.400",
            "longitude": "77.638",
            "gps_accuracy_m": "600",
            "gps_permission_granted": "true",
        },
        headers={**cit_headers, "Idempotency-Key": idem_key},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == rep["id"]
    assert replay.json()["idempotent_replay"] is True

    # Privacy & EXIF check: another citizen is forbidden; responder gets EXIF-stripped JPEG
    other_img = await client.get(rep["image_url"], headers=other_headers)
    assert other_img.status_code == 403

    resp_img = await client.get(rep["image_url"], headers=resp_headers)
    assert resp_img.status_code == 200
    assert resp_img.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(resp_img.content)) as saved_img:
        assert len(saved_img.getexif()) == 0

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_visual_convergence_duplicate_suppression_criticality_verification_and_audit(
    client: AsyncClient,
    seeded_users,
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    from frostline.core.config import get_settings

    get_settings.cache_clear()

    # Stub replaceable CV provider returning a high-confidence avalanche detection
    avalanche_result = VisionClassificationResult(
        inference_status=InferenceStatus.COMPLETED,
        predicted_category=VisualIncidentCategory.AVALANCHE_DEBRIS,
        confidence=0.89,
        secondary_categories=[
            SecondaryCategoryScore(
                category=VisualIncidentCategory.SNOW_BLOCKED_ROAD, confidence=0.62
            )
        ],
        visual_evidence=["Large fractured snow debris cone across mountain road"],
        model_name="test-vision-bench",
        model_version="0.1-test",
        inferred_at=datetime.now(UTC),
        abstained=False,
        uncertainty_reason=None,
    )
    monkeypatch.setattr(
        classifier,
        "resolve_vision_provider",
        lambda: _FixedVisionProvider(avalanche_result),
    )

    cit1_headers = make_auth_headers(seeded_users["citizen"])
    cit2_headers = make_auth_headers(seeded_users["citizen_other"])
    resp_headers = make_auth_headers(seeded_users["field_responder"])
    cmd_headers = make_auth_headers(seeded_users["commander"])

    # Record verified demographics for Losar so Population Exposure uses real verified data
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 340,
            "households": 74,
            "elderly_count": 44,
            "children_under_5_count": 21,
            "disabled_count": 9,
            "pregnant_lactating_count": 5,
            "chronic_medical_count": 12,
            "provenance": "verified",
            "source": "Panchayat winter register",
        },
        headers=resp_headers,
    )

    img_a = _make_test_jpeg(pattern="stripes")
    img_b = _make_test_jpeg(pattern="diagonal")

    # 1. Citizen 1 uploads photograph near Kunzum-Losar corridor
    r1 = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("slide1.jpg", img_a, "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.418",
            "longitude": "77.690",
            "gps_accuracy_m": "18",
            "gps_permission_granted": "true",
            "citizen_description": "Avalanche debris blocking NH-505 near Losar.",
        },
        headers={**cit1_headers, "Idempotency-Key": f"k1-{uuid.uuid4()}"},
    )
    assert r1.status_code == 201
    rep1 = r1.json()
    assert rep1["geospatial_assessment"]["within_road_corridor"] is True
    assert rep1["criticality"]["score"] > 35.0
    assert rep1["is_probable_duplicate"] is False

    # 2. Citizen 2 uploads the EXACT SAME photo (re-forwarded duplicate!) -> must NOT corroborate!
    r_dup = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("forwarded.jpg", img_a, "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.419",
            "longitude": "77.691",
            "gps_accuracy_m": "25",
            "gps_permission_granted": "true",
        },
        headers={**cit2_headers, "Idempotency-Key": f"k2-{uuid.uuid4()}"},
    )
    assert r_dup.status_code == 201
    assert r_dup.json()["cluster_id"] == rep1["cluster_id"]
    assert r_dup.json()["is_probable_duplicate"] is True

    # 3. Citizen 2 takes a genuinely DIFFERENT photograph -> increments independent corroboration!
    r_indep = await client.post(
        "/api/v1/visual/reports",
        files={"image": ("angle2.jpg", img_b, "image/jpeg")},
        data={
            "district_code": "IN-HP-LS",
            "latitude": "32.4185",
            "longitude": "77.6905",
            "gps_accuracy_m": "15",
            "gps_permission_granted": "true",
        },
        headers={**cit2_headers, "Idempotency-Key": f"k3-{uuid.uuid4()}"},
    )
    assert r_indep.status_code == 201
    assert r_indep.json()["cluster_id"] == rep1["cluster_id"]
    assert r_indep.json()["is_probable_duplicate"] is False

    # Verify cluster counts: 3 total reports, 1 duplicate suppressed, 2 independent corroborations
    clusters_res = await client.get(
        "/api/v1/visual/districts/IN-HP-LS/clusters", headers=cmd_headers
    )
    assert clusters_res.status_code == 200
    clusters = clusters_res.json()
    assert len(clusters) == 1
    cluster = clusters[0]
    assert cluster["report_count"] == 3
    assert cluster["duplicate_count"] == 1
    assert cluster["independent_corroboration_count"] == 2
    assert cluster["verification_status"] == "community_corroborated"
    assert cluster["provenance"] == "estimated"  # still NOT verified until human responder acts!

    # Cross-district access denied for Chamoli
    cross_district = await client.get(
        "/api/v1/visual/districts/IN-UK-CH/clusters", headers=cmd_headers
    )
    assert cross_district.status_code == 403

    # Citizen cannot verify incident
    cit_verify = await client.post(
        f"/api/v1/visual/reports/{rep1['id']}/verify",
        json={"verification_status": "responder_verified", "expected_version": 1},
        headers=cit1_headers,
    )
    assert cit_verify.status_code == 403

    # Responder verifies incident + opens an OPEN operational action (requiring Commander dispatch)
    ver = await client.post(
        f"/api/v1/visual/reports/{rep1['id']}/verify",
        json={
            "verification_status": "responder_verified",
            "verified_category": "avalanche_debris",
            "expected_version": 1,
            "notes": "Confirmed 4m avalanche debris cone on NH-505.",
            "create_operational_action": True,
            "action_title": "Clear avalanche debris near Losar approach",
        },
        headers=resp_headers,
    )
    assert ver.status_code == 200
    assert ver.json()["verification_status"] == "responder_verified"
    assert ver.json()["provenance"] == "verified"

    # Stale expected_version returns 409 conflict
    stale = await client.post(
        f"/api/v1/visual/reports/{rep1['id']}/verify",
        json={"verification_status": "rejected", "expected_version": 1},
        headers=resp_headers,
    )
    assert stale.status_code == 409

    # Assign responder to cluster
    refreshed_clusters = (
        await client.get("/api/v1/visual/districts/IN-HP-LS/clusters", headers=cmd_headers)
    ).json()
    c_ver = refreshed_clusters[0]["version"]
    assign = await client.post(
        f"/api/v1/visual/clusters/{cluster['id']}/assign",
        json={
            "responder_user_id": str(seeded_users["field_responder"].id),
            "expected_version": c_ver,
            "note": "BRO patrol assigned to inspect site.",
        },
        headers=cmd_headers,
    )
    assert assign.status_code == 200
    assert assign.json()["assigned_responder_id"] == str(seeded_users["field_responder"].id)
    assert assign.json()["linked_action_id"] is not None

    # Export privacy-stripped verified dataset labels for future Himalayan CV fine-tuning
    ds = await client.get("/api/v1/visual/dataset-export", headers=cmd_headers)
    assert ds.status_code == 200
    assert ds.json()["sample_count"] == 1
    assert ds.json()["samples"][0]["verified_category"] == "avalanche_debris"

    # Cryptographic audit ledger remains 100% intact
    audit = await client.get("/api/v1/audit/verify", headers=cmd_headers)
    assert audit.status_code == 200 and audit.json()["valid"] is True

    get_settings.cache_clear()
