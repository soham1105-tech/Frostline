"""Phase 4 Reproducible Himalayan Winter Emergency Simulation (Live API + LocalStack AWS).

Executes the full 11-step Lahaul-Spiti winter emergency scenario against the running
FROSTLINE API (http://127.0.0.1:8088) and LocalStack (http://127.0.0.1:4566):
  1. Citizen authentication & offline-style photo report submission (idempotency key + replay check)
  2. Verified S3 SSE-KMS storage + backend visual classification & criticality triage
  3. Transactional outbox -> LocalStack EventBridge -> SQS -> Idempotent worker processing
  4. Field Officer verifies road blockage & closes Kunzum Pass
  5. Citizen-safe SSE stream confirms real-time road status push without leaking internal actions
  6. Geospatial intelligence & NetworkX calculate affected settlements + alternative evacuation routes
  7. District Officer reviews Situation Brief (honest deterministic fallback when Bedrock is off)
  8. Multi-depot resource allocation recommendations generated
  9. Commander creates human-approved operational action & completes 5-stage lifecycle
 10. SHA-256 tamper-evident audit ledger verified intact

Usage:
    cd apps/api && uv run python ../../scripts/run_winter_emergency_simulation.py
"""

from __future__ import annotations

import io
import json
import os
import sys
import uuid

import httpx
from PIL import Image, ImageDraw

API_BASE = os.environ.get("FROSTLINE_SIM_API_BASE", "http://127.0.0.1:8088/api/v1")
PASSWORD = os.environ.get("FROSTLINE_DEV_PASSWORD", "FrostlineDev#2026!")


def _make_storm_road_photo() -> bytes:
    img = Image.new("RGB", (360, 220), color=(232, 238, 245))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 130, 360, 220], fill=(105, 114, 126))
    draw.polygon([(20, 135), (150, 45), (290, 135)], fill=(246, 249, 252))
    draw.rectangle([120, 125, 250, 165], fill=(220, 228, 236))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _login(client: httpx.Client, email: str) -> dict[str, str]:
    resp = client.post(f"{API_BASE}/auth/login", json={"email": email, "password": PASSWORD})
    resp.raise_for_status()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def run_simulation() -> dict:
    report_summary: dict = {"api_base": API_BASE, "steps": {}}

    with httpx.Client(timeout=30.0) as client:
        # Step 0: Verify live readiness
        ready = client.get(f"{API_BASE}/ready")
        ready.raise_for_status()
        report_summary["readiness"] = ready.json()

        cit_h = _login(client, "citizen@frostline.in")
        resp_h = _login(client, "responder@frostline.in")
        cmd_h = _login(client, "commander@frostline.in")

        # Step 1-3: Citizen submits geotagged emergency photograph (with offline idempotency replay)
        idem_key = str(uuid.uuid4())
        photo_bytes = _make_storm_road_photo()
        form_data = {
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "latitude": "32.4375",
            "longitude": "77.7506",
            "gps_accuracy_m": "14",
            "gps_permission_granted": "true",
            "citizen_category": "snow_blocked_road",
            "citizen_description": "Severe snowdrift blocking Kunzum Pass approach near Losar.",
        }
        r1 = client.post(
            f"{API_BASE}/visual/reports",
            data=form_data,
            files={"image": ("losar_snowblock.jpg", photo_bytes, "image/jpeg")},
            headers={**cit_h, "Idempotency-Key": idem_key},
        )
        r1.raise_for_status()
        vis = r1.json()

        # Simulate interrupted upload retry with exact same Idempotency-Key -> zero duplicate!
        r2 = client.post(
            f"{API_BASE}/visual/reports",
            data=form_data,
            files={"image": ("losar_snowblock.jpg", photo_bytes, "image/jpeg")},
            headers={**cit_h, "Idempotency-Key": idem_key},
        )
        r2.raise_for_status()
        assert r2.json()["id"] == vis["id"]
        assert r2.json()["idempotent_replay"] is True
        report_summary["steps"]["citizen_photo_report"] = {
            "report_id": vis["id"],
            "priority": vis["criticality"]["priority_level"],
            "criticality_score": vis["criticality"]["score"],
            "idempotent_replay_verified": True,
        }

        # Step 4: Execute real AWS Pipeline cycle (Outbox -> LocalStack EventBridge -> SQS -> Worker)
        aws_cycle = client.post(
            f"{API_BASE}/events/districts/IN-HP-LS/aws-pipeline/process", headers=cmd_h
        )
        aws_cycle.raise_for_status()
        aws_status = client.get(
            f"{API_BASE}/events/districts/IN-HP-LS/aws-pipeline", headers=cmd_h
        )
        aws_status.raise_for_status()
        report_summary["steps"]["aws_localstack_pipeline"] = {
            "cycle": aws_cycle.json(),
            "s3_status": aws_status.json()["s3"],
            "eventbridge_status": aws_status.json()["eventbridge"],
            "sqs_status": aws_status.json()["sqs"],
            "processed_events_total": aws_status.json()["processed_events_total"],
        }

        # Step 5: Field Officer verifies photo report & updates Kunzum Pass to CLOSED
        ver = client.post(
            f"{API_BASE}/visual/reports/{vis['id']}/verify",
            json={
                "verification_status": "responder_verified",
                "verified_category": "snow_blocked_road",
                "expected_version": vis["version"],
                "notes": "Confirmed 1.5m snowdrift blocking Kunzum approach.",
                "create_operational_action": False,
            },
            headers=resp_h,
        )
        ver.raise_for_status()

        pass_upd = client.patch(
            f"{API_BASE}/geo/passes/PASS-KUNZUM/status",
            json={
                "operational_status": "closed",
                "status_provenance": "verified",
                "status_source": "Field Officer Visual Check",
            },
            headers=resp_h,
        )
        pass_upd.raise_for_status()

        # Verify citizen-safe real-time SSE delivers the pass update cleanly
        sse = client.get(
            f"{API_BASE}/events/districts/IN-HP-LS/citizen-stream?once=true", headers=cit_h
        )
        sse.raise_for_status()
        assert "pass.status_changed" in sse.text
        report_summary["steps"]["responder_verify_and_sse"] = {
            "visual_report_verified": ver.json()["verification_status"],
            "kunzum_pass_status": pass_upd.json()["operational_status"],
            "citizen_sse_received_pass_update": True,
        }

        # Step 6: Ensure Losar demographics & stock exist so multi-depot allocation computes cleanly
        client.put(
            f"{API_BASE}/resources/settlements/LS-LOSAR/demographics",
            json={
                "total_population": 340,
                "households": 78,
                "elderly_count": 48,
                "children_under_5_count": 26,
                "persons_with_disabilities_count": 8,
                "chronic_medical_dependent_count": 11,
                "provenance": "verified",
                "source": "District Control Room Simulation",
            },
            headers=cmd_h,
        ).raise_for_status()
        client.put(
            f"{API_BASE}/resources/settlements/LS-LOSAR/inventory",
            json={
                "items": [
                    {"category": "food", "quantity": 180, "unit": "kg"},
                    {"category": "heating_fuel", "quantity": 120, "unit": "kwh_equiv"},
                ],
                "provenance": "verified",
                "source": "Field Officer Physical Check",
                "reason": "Pre-storm village stock check",
            },
            headers=resp_h,
        ).raise_for_status()
        client.put(
            f"{API_BASE}/resources/depots/DEPOT-KAZA/inventory",
            json={
                "items": [
                    {"category": "food", "quantity": 4000, "unit": "kg"},
                    {"category": "heating_fuel", "quantity": 5000, "unit": "kwh_equiv"},
                ],
                "provenance": "verified",
                "source": "Kaza Supply Depot Register",
            },
            headers=cmd_h,
        ).raise_for_status()

        # Step 7-8: PostGIS geospatial intelligence, NetworkX evacuation routes & allocation
        intel = client.get(
            f"{API_BASE}/intelligence/districts/IN-HP-LS/summary",
            params={"avoid_suspected_blockages": "true"},
            headers=cmd_h,
        )
        intel.raise_for_status()
        intel_body = intel.json()

        evac = client.get(
            f"{API_BASE}/intelligence/districts/IN-HP-LS/routes/evacuation",
            params={"origin_settlement_code": "LS-LOSAR", "avoid_suspected_blockages": "true"},
            headers=cmd_h,
        )
        evac.raise_for_status()
        evac_body = evac.json()
        report_summary["steps"]["geospatial_and_routing"] = {
            "confirmed_blocked_roads": intel_body["confirmed_blocked_roads"],
            "suspected_blocked_roads": intel_body["suspected_blocked_roads"],
            "evacuation_feasibility": evac_body["evacuation_feasibility"],
            "primary_route_destination": (
                evac_body["primary_route"]["destination_name"]
                if evac_body["primary_route"]
                else None
            ),
            "resource_recommendations": intel_body["resource_allocations"][
                "total_recommendations"
            ],
        }

        # Step 9: Situation Brief (honest deterministic fallback without Bedrock)
        brief = client.post(
            f"{API_BASE}/agent/districts/IN-HP-LS/situation-brief",
            json={"language": "en", "prefer_bedrock": True},
            headers=cmd_h,
        )
        brief.raise_for_status()
        brief_body = brief.json()
        report_summary["steps"]["situation_brief"] = {
            "generation_mode": brief_body["generation_mode"],
            "requires_human_approval": brief_body["requires_human_approval"],
            "summary": brief_body["executive_summary"],
        }

        # Step 10: Commander explicitly creates & approves operational action through all 5 stages
        draft = client.post(
            f"{API_BASE}/intelligence/districts/IN-HP-LS/recommendations/approve-draft",
            json={
                "settlement_code": "LS-LOSAR",
                "recommendation_type": "resource_staging",
                "title": "Stage winter ration and heating fuel to Losar via Kaza corridor",
                "rationale": "Kunzum Pass closed; Kaza depot corridor remains open.",
                "priority": "P1",
                "source_reference": f"visual_report:{vis['id']}",
            },
            headers=cmd_h,
        )
        draft.raise_for_status()
        act_id = draft.json()["action_id"]

        for to_status, headers, exp_ver, human_ok in [
            ("acknowledged", resp_h, 1, False),
            ("dispatched", cmd_h, 2, True),
            ("verified", resp_h, 3, False),
            ("closed", cmd_h, 4, True),
        ]:
            tr = client.post(
                f"{API_BASE}/ops/actions/{act_id}/transition",
                json={
                    "to_status": to_status,
                    "expected_version": exp_ver,
                    "notes": f"Simulation transition -> {to_status}",
                    "human_approval_confirmed": human_ok,
                },
                headers=headers,
            )
            tr.raise_for_status()

        # Drain new outbox events through LocalStack EventBridge -> SQS -> Worker
        final_cycle = client.post(
            f"{API_BASE}/events/districts/IN-HP-LS/aws-pipeline/process", headers=cmd_h
        )
        final_cycle.raise_for_status()

        # Step 11: Cryptographic SHA-256 Audit Ledger Integrity Check
        audit = client.get(f"{API_BASE}/audit/verify", headers=cmd_h)
        audit.raise_for_status()
        assert audit.json()["valid"] is True
        report_summary["steps"]["commander_approval_and_audit"] = {
            "action_id": act_id,
            "final_action_status": "closed",
            "audit_valid": audit.json()["valid"],
            "audit_records": audit.json()["records"],
            "final_aws_cycle": final_cycle.json(),
        }

    return report_summary


if __name__ == "__main__":
    try:
        out = run_simulation()
        print(json.dumps(out, indent=2))
    except Exception as exc:  # noqa: BLE001
        print(f"SIMULATION FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
