"""Spatial-temporal + visual similarity incident convergence and duplicate suppression."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from geoalchemy2.elements import WKTElement
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.community.models import VerificationStatus
from frostline.vision.models import (
    PriorityLevel,
    VisualIncidentCategory,
    VisualIncidentCluster,
    VisualReport,
)
from frostline.vision.storage import dhash_hamming_distance

CLUSTER_RADIUS_METERS = 1500.0
CLUSTER_WINDOW_HOURS = 6
PERCEPTUAL_DUPLICATE_HAMMING_MAX = 8

_PRIORITY_RANK = {
    PriorityLevel.P0.value: 4,
    PriorityLevel.P1.value: 3,
    PriorityLevel.P2.value: 2,
    PriorityLevel.P3.value: 1,
}


@dataclass(frozen=True)
class ConvergenceOutcome:
    cluster: VisualIncidentCluster
    is_new_cluster: bool
    is_probable_duplicate: bool
    duplicate_reason: str | None
    duplicate_of_report_id: uuid.UUID | None


def _effective_category(
    predicted: VisualIncidentCategory,
    citizen: VisualIncidentCategory | None,
) -> VisualIncidentCategory:
    if predicted != VisualIncidentCategory.OTHER_UNKNOWN:
        return predicted
    if citizen is not None:
        return citizen
    return VisualIncidentCategory.OTHER_UNKNOWN


def _categories_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    return (
        a == VisualIncidentCategory.OTHER_UNKNOWN.value
        or b == VisualIncidentCategory.OTHER_UNKNOWN.value
    )


async def converge_visual_report_into_cluster(
    session: AsyncSession,
    *,
    district_code: str,
    reporter_user_id: uuid.UUID,
    latitude: float,
    longitude: float,
    image_sha256: str,
    image_dhash: str,
    predicted_category: VisualIncidentCategory,
    citizen_category: VisualIncidentCategory | None,
    criticality_score: float,
    priority_level: PriorityLevel,
    nearest_road_segment_code: str | None,
    affected_settlement_codes: list[str],
    actor_role: str,
) -> ConvergenceOutcome:
    """Attach incoming visual report to an existing cluster or create a new one.

    Strictly suppresses duplicate uploads (same user, exact SHA-256, or dHash Hamming <= 8)
    so duplicate re-uploads NEVER inflate independent_corroboration_count.
    """
    now = datetime.now(UTC)
    window_start = now - timedelta(hours=CLUSTER_WINDOW_HOURS)
    eff_cat = _effective_category(predicted_category, citizen_category)

    # 1. Find candidate clusters within 1.5 km and 6 hours in the same district
    candidate_ids = [
        row[0]
        for row in (
            await session.execute(
                text(
                    "SELECT id FROM visual_incident_clusters "
                    "WHERE district_code = :district "
                    "AND updated_at >= :window_start "
                    "AND verification_status != 'rejected' "
                    "AND ST_DWithin(centroid_geom::geography, "
                    "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, :radius) "
                    "ORDER BY ST_Distance(centroid_geom::geography, "
                    "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) ASC "
                    "LIMIT 5"
                ),
                {
                    "district": district_code,
                    "window_start": window_start,
                    "lon": longitude,
                    "lat": latitude,
                    "radius": CLUSTER_RADIUS_METERS,
                },
            )
        ).all()
    ]

    matched_cluster: VisualIncidentCluster | None = None
    for cid in candidate_ids:
        cluster = await session.get(VisualIncidentCluster, cid)
        if cluster is not None and _categories_compatible(cluster.primary_category, eff_cat.value):
            matched_cluster = cluster
            break

    # 2. If no matching spatial-temporal cluster exists, create a new one
    if matched_cluster is None:
        cluster = VisualIncidentCluster(
            district_code=district_code,
            centroid_lat=latitude,
            centroid_lon=longitude,
            centroid_geom=WKTElement(f"POINT({longitude} {latitude})", srid=4326),
            primary_category=eff_cat.value,
            verification_status=VerificationStatus.UNVERIFIED.value,
            provenance="estimated",
            report_count=1,
            independent_corroboration_count=1,
            duplicate_count=0,
            max_criticality_score=criticality_score,
            priority_level=priority_level.value,
            nearest_road_segment_code=nearest_road_segment_code,
            affected_settlement_codes=affected_settlement_codes,
            evolution_history=[
                {
                    "timestamp": now.isoformat(),
                    "event_type": "cluster_opened",
                    "summary": (
                        f"Initial visual report received ({eff_cat.value}, "
                        f"provisional {priority_level.value} / {criticality_score:.1f})."
                    ),
                    "actor_role": actor_role,
                }
            ],
            version=1,
            created_at=now,
            updated_at=now,
        )
        session.add(cluster)
        await session.flush()
        return ConvergenceOutcome(
            cluster=cluster,
            is_new_cluster=True,
            is_probable_duplicate=False,
            duplicate_reason=None,
            duplicate_of_report_id=None,
        )

    # 3. Inspect existing reports in the matched cluster for duplicate vs. independent corroboration
    existing_reports = (
        await session.execute(
            select(VisualReport)
            .where(VisualReport.cluster_id == matched_cluster.id)
            .order_by(VisualReport.created_at.asc())
        )
    ).scalars().all()

    is_dup = False
    dup_reason: str | None = None
    dup_of_id: uuid.UUID | None = None

    for prev in existing_reports:
        if prev.image_sha256 == image_sha256:
            is_dup = True
            dup_reason = "Exact identical photograph (SHA-256 match) already in incident cluster."
            dup_of_id = prev.id
            break
        hamming = dhash_hamming_distance(prev.image_dhash, image_dhash)
        if hamming <= PERCEPTUAL_DUPLICATE_HAMMING_MAX:
            is_dup = True
            dup_reason = (
                f"Perceptually near-identical photograph (dHash Hamming {hamming}/64) "
                "already in incident cluster."
            )
            dup_of_id = prev.id
            break
        if not prev.is_probable_duplicate and prev.reporter_user_id == reporter_user_id:
            is_dup = True
            dup_reason = (
                "Multiple uploads from the same reporter within cluster window "
                "do not count as independent corroboration."
            )
            dup_of_id = prev.id
            break

    # Update cluster aggregates cleanly
    old_count = matched_cluster.report_count
    new_count = old_count + 1
    new_lat = (matched_cluster.centroid_lat * old_count + latitude) / new_count
    new_lon = (matched_cluster.centroid_lon * old_count + longitude) / new_count

    matched_cluster.report_count = new_count
    matched_cluster.centroid_lat = round(new_lat, 6)
    matched_cluster.centroid_lon = round(new_lon, 6)
    matched_cluster.centroid_geom = WKTElement(f"POINT({new_lon} {new_lat})", srid=4326)

    if is_dup:
        matched_cluster.duplicate_count += 1
        event_type = "probable_duplicate_linked"
        event_summary = f"Probable duplicate upload linked (corroboration unchanged): {dup_reason}"
    else:
        matched_cluster.independent_corroboration_count += 1
        if (
            matched_cluster.verification_status == VerificationStatus.UNVERIFIED.value
            and matched_cluster.independent_corroboration_count >= 2
        ):
            matched_cluster.verification_status = VerificationStatus.COMMUNITY_CORROBORATED.value
        event_type = "independent_corroboration"
        event_summary = (
            f"Independent visual report converged "
            f"(corroboration={matched_cluster.independent_corroboration_count})."
        )

    if (
        matched_cluster.primary_category == VisualIncidentCategory.OTHER_UNKNOWN.value
        and eff_cat != VisualIncidentCategory.OTHER_UNKNOWN
    ):
        matched_cluster.primary_category = eff_cat.value

    if criticality_score > matched_cluster.max_criticality_score:
        matched_cluster.max_criticality_score = criticality_score
    if _PRIORITY_RANK[priority_level.value] > _PRIORITY_RANK[matched_cluster.priority_level]:
        matched_cluster.priority_level = priority_level.value

    merged_settlements = sorted(
        set(matched_cluster.affected_settlement_codes).union(affected_settlement_codes)
    )
    matched_cluster.affected_settlement_codes = merged_settlements
    if not matched_cluster.nearest_road_segment_code and nearest_road_segment_code:
        matched_cluster.nearest_road_segment_code = nearest_road_segment_code

    history = list(matched_cluster.evolution_history or [])
    history.append(
        {
            "timestamp": now.isoformat(),
            "event_type": event_type,
            "summary": event_summary,
            "actor_role": actor_role,
        }
    )
    matched_cluster.evolution_history = history
    matched_cluster.version += 1
    matched_cluster.updated_at = now
    await session.flush()

    return ConvergenceOutcome(
        cluster=matched_cluster,
        is_new_cluster=False,
        is_probable_duplicate=is_dup,
        duplicate_reason=dup_reason,
        duplicate_of_report_id=dup_of_id,
    )
