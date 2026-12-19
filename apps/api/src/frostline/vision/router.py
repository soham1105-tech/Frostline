"""Visual Emergency Intelligence REST API: Snap, Detect, Assess, Converge, Verify."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from geoalchemy2.elements import WKTElement
from sqlalchemy import case, desc, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, get_current_user, require_roles
from frostline.community.models import VerificationStatus
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.core.rate_limit import enforce_rate_limit
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.geospatial.models import Settlement
from frostline.operations.models import ActionStatus, ActionStatusHistory, OperationalAction
from frostline.vision import classifier
from frostline.vision.clustering import converge_visual_report_into_cluster
from frostline.vision.consequence import assess_geospatial_consequences
from frostline.vision.criticality import (
    CRITICALITY_WEIGHTS,
    compute_incident_criticality,
)
from frostline.vision.models import (
    InferenceStatus,
    PriorityLevel,
    VisualIncidentCategory,
    VisualIncidentCluster,
    VisualReport,
)
from frostline.vision.schemas import (
    ClusterEvolutionEvent,
    CriticalityAssessment,
    DatasetExportResponse,
    GeospatialConsequenceAssessment,
    SecondaryCategoryScore,
    VerifiedDatasetSample,
    VisionClassificationResult,
    VisionStatusResponse,
    VisualClusterAssignRequest,
    VisualClusterResponse,
    VisualReportResponse,
    VisualReportVerifyRequest,
)
from frostline.vision.storage import (
    delete_sanitized_image,
    generate_presigned_image_url,
    read_sanitized_image,
    save_sanitized_media,
    validate_and_sanitize_image,
)

router = APIRouter(prefix="/visual", tags=["visual-intelligence"])


def _to_report_response(
    r: VisualReport, *, idempotent_replay: bool = False
) -> VisualReportResponse:
    return VisualReportResponse(
        id=r.id,
        cluster_id=r.cluster_id,
        district_code=r.district_code,
        settlement_code=r.settlement_code,
        reporter_user_id=r.reporter_user_id,
        idempotency_key=r.idempotency_key,
        latitude=r.latitude,
        longitude=r.longitude,
        gps_accuracy_m=r.gps_accuracy_m,
        gps_permission_granted=r.gps_permission_granted,
        captured_at=r.captured_at,
        citizen_description=r.citizen_description,
        citizen_category=(
            VisualIncidentCategory(r.citizen_category) if r.citizen_category else None
        ),
        image_url=f"/api/v1/visual/reports/{r.id}/image",
        image_sha256=r.image_sha256,
        image_dhash=r.image_dhash,
        image_width=r.image_width,
        image_height=r.image_height,
        image_size_bytes=r.image_size_bytes,
        retention_expires_at=r.retention_expires_at,
        classification=VisionClassificationResult(
            inference_status=InferenceStatus(r.ai_inference_status),
            predicted_category=VisualIncidentCategory(r.ai_predicted_category),
            confidence=r.ai_confidence,
            secondary_categories=[
                SecondaryCategoryScore(**item) for item in (r.ai_secondary_categories or [])
            ],
            visual_evidence=list(r.ai_visual_evidence or []),
            model_name=r.ai_model_name,
            model_version=r.ai_model_version,
            inferred_at=r.ai_inferred_at,
            abstained=r.ai_abstained,
            uncertainty_reason=r.ai_uncertainty_reason,
            is_validated_himalayan_classifier=False,
        ),
        is_probable_duplicate=r.is_probable_duplicate,
        duplicate_reason=r.duplicate_reason,
        duplicate_of_report_id=r.duplicate_of_report_id,
        geospatial_assessment=GeospatialConsequenceAssessment(**(r.geospatial_assessment or {})),
        criticality=CriticalityAssessment(**r.criticality_breakdown),
        verification_status=VerificationStatus(r.verification_status),
        verified_category=(
            VisualIncidentCategory(r.verified_category) if r.verified_category else None
        ),
        provenance=DataProvenance(r.provenance),
        verified_by_user_id=r.verified_by_user_id,
        verified_at=r.verified_at,
        verification_notes=r.verification_notes,
        version=r.version,
        created_at=r.created_at,
        updated_at=r.updated_at,
        idempotent_replay=idempotent_replay,
    )


def _to_cluster_response(
    c: VisualIncidentCluster, reports: list[VisualReport]
) -> VisualClusterResponse:
    return VisualClusterResponse(
        id=c.id,
        district_code=c.district_code,
        centroid_lat=c.centroid_lat,
        centroid_lon=c.centroid_lon,
        primary_category=VisualIncidentCategory(c.primary_category),
        verification_status=VerificationStatus(c.verification_status),
        provenance=DataProvenance(c.provenance),
        report_count=c.report_count,
        independent_corroboration_count=c.independent_corroboration_count,
        duplicate_count=c.duplicate_count,
        max_criticality_score=c.max_criticality_score,
        priority_level=PriorityLevel(c.priority_level),
        nearest_road_segment_code=c.nearest_road_segment_code,
        affected_settlement_codes=list(c.affected_settlement_codes or []),
        assigned_responder_id=c.assigned_responder_id,
        linked_action_id=c.linked_action_id,
        evolution_history=[
            ClusterEvolutionEvent(**ev) for ev in (c.evolution_history or [])
        ],
        version=c.version,
        created_at=c.created_at,
        updated_at=c.updated_at,
        reports=[_to_report_response(r) for r in reports],
    )


@router.get("/status", response_model=VisionStatusResponse)
async def get_vision_status(
    _: User = Depends(get_current_user),
) -> VisionStatusResponse:
    settings = get_settings()
    prov = classifier.resolve_vision_provider()
    configured = prov.provider_id != "unconfigured"
    return VisionStatusResponse(
        provider=prov.provider_id,
        status="configured" if configured else "unconfigured",
        model_name=prov.model_name,
        model_version=prov.model_version,
        abstention_threshold=settings.vision_confidence_abstention_threshold,
        taxonomy=[c.value for c in VisualIncidentCategory],
        criticality_weights=CRITICALITY_WEIGHTS,
        provisional_notice=(
            "AI classifications and P0-P3 criticality labels are provisional decision support. "
            "Human responder verification is mandatory before operational action."
        ),
        readiness_note=(
            "Generic vision models are not clinically or field-validated Himalayan disaster "
            "classifiers. Every human-verified incident contributes to a future locally fine-tuned "
            "Lahaul-Spiti dataset via /api/v1/visual/dataset-export."
        ),
    )


@router.post("/reports", response_model=VisualReportResponse)
async def submit_visual_report(
    request: Request,
    response: Response,
    image: UploadFile = File(...),
    district_code: str = Form("IN-HP-LS"),
    latitude: float = Form(...),
    longitude: float = Form(...),
    gps_accuracy_m: float | None = Form(None),
    gps_permission_granted: bool = Form(True),
    captured_at: datetime | None = Form(None),
    citizen_description: str | None = Form(None),
    citizen_category: VisualIncidentCategory | None = Form(None),
    settlement_code: str | None = Form(None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> VisualReportResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="visual_report",
        limit=settings.visual_rate_limit_per_minute,
        window_seconds=60,
        subject=str(actor.id),
    )

    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, district.code)

    if not gps_permission_granted:
        raise AppError(
            code="gps_permission_required",
            message="Explicit GPS location permission is required for visual incident submission.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        raise AppError(
            code="invalid_coordinates",
            message="Latitude must be in [-90, 90] and longitude in [-180, 180].",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if gps_accuracy_m is not None and gps_accuracy_m < 0:
        raise AppError(
            code="invalid_gps_accuracy",
            message="GPS accuracy must be non-negative.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if citizen_description and len(citizen_description.strip()) > 1000:
        raise AppError(
            code="description_too_long",
            message="Citizen description must be 1000 characters or fewer.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    if settlement_code:
        settlement = await session.get(Settlement, settlement_code)
        if settlement is None or settlement.district_code != district.code:
            raise AppError(
                code="settlement_not_found",
                message=f"Settlement '{settlement_code}' not found in district '{district.code}'.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    actor_id = actor.id
    idem_key = (idempotency_key or "").strip() or str(uuid.uuid4())
    existing = (
        await session.execute(
            select(VisualReport).where(
                VisualReport.reporter_user_id == actor_id,
                VisualReport.idempotency_key == idem_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _to_report_response(existing, idempotent_replay=True)

    # 1. Validate, scrub EXIF/PII, compress, and hash uploaded photograph
    raw_bytes = await image.read()
    sanitized = validate_and_sanitize_image(
        raw_bytes,
        content_type=image.content_type,
        max_bytes=settings.media_max_upload_bytes,
    )

    # 2. Run replaceable CV classifier (strictly image-only; never auto-verifies)
    prov = classifier.resolve_vision_provider()
    cv_result = await prov.classify(sanitized.jpeg_bytes)

    # 3. Run PostGIS + NetworkX geospatial consequence analysis
    geo_assessment = await assess_geospatial_consequences(
        session,
        district_code=district.code,
        latitude=latitude,
        longitude=longitude,
        gps_accuracy_m=gps_accuracy_m,
    )

    # 4. Compute deterministic 0-100 provisional criticality score
    criticality = compute_incident_criticality(
        classification=cv_result,
        geospatial=geo_assessment,
        citizen_category=citizen_category,
        gps_accuracy_m=gps_accuracy_m,
    )

    # 5. Converge into spatial-temporal-visual cluster (suppressing duplicate corroboration)
    affected_codes = [s.settlement_code for s in geo_assessment.affected_settlements]
    convergence = await converge_visual_report_into_cluster(
        session,
        district_code=district.code,
        reporter_user_id=actor.id,
        latitude=latitude,
        longitude=longitude,
        image_sha256=sanitized.sha256,
        image_dhash=sanitized.dhash,
        predicted_category=cv_result.predicted_category,
        citizen_category=citizen_category,
        criticality_score=criticality.score,
        priority_level=criticality.priority_level,
        nearest_road_segment_code=geo_assessment.nearest_road_segment_code,
        affected_settlement_codes=affected_codes,
        actor_role=actor.role_enum.value,
    )

    # 6. Persist sanitized image outside webroot (local dev / private S3 SSE-KMS in prod)
    now = datetime.now(UTC)
    report_id = uuid.uuid4()
    stored_media = save_sanitized_media(
        district.code,
        report_id,
        sanitized.jpeg_bytes,
        sha256=sanitized.sha256,
    )
    resolved_settlement = settlement_code or geo_assessment.nearest_settlement_code

    report = VisualReport(
        id=report_id,
        cluster_id=convergence.cluster.id,
        district_code=district.code,
        settlement_code=resolved_settlement,
        reporter_user_id=actor.id,
        idempotency_key=idem_key,
        latitude=latitude,
        longitude=longitude,
        geom=WKTElement(f"POINT({longitude} {latitude})", srid=4326),
        gps_accuracy_m=gps_accuracy_m,
        gps_permission_granted=True,
        captured_at=captured_at or now,
        citizen_description=citizen_description.strip() if citizen_description else None,
        citizen_category=citizen_category.value if citizen_category else None,
        image_storage_backend=stored_media.backend,
        image_storage_bucket=stored_media.bucket,
        image_kms_key_id=stored_media.kms_key_id,
        image_storage_key=stored_media.key,
        image_sha256=sanitized.sha256,
        image_dhash=sanitized.dhash,
        image_mime_type=sanitized.mime_type,
        image_size_bytes=sanitized.size_bytes,
        image_width=sanitized.width,
        image_height=sanitized.height,
        retention_expires_at=now + timedelta(days=settings.media_retention_days),
        ai_inference_status=cv_result.inference_status.value,
        ai_predicted_category=cv_result.predicted_category.value,
        ai_confidence=cv_result.confidence,
        ai_secondary_categories=[s.model_dump(mode="json") for s in cv_result.secondary_categories],
        ai_visual_evidence=cv_result.visual_evidence,
        ai_model_name=cv_result.model_name,
        ai_model_version=cv_result.model_version,
        ai_inferred_at=cv_result.inferred_at,
        ai_abstained=cv_result.abstained,
        ai_uncertainty_reason=cv_result.uncertainty_reason,
        is_probable_duplicate=convergence.is_probable_duplicate,
        duplicate_reason=convergence.duplicate_reason,
        duplicate_of_report_id=convergence.duplicate_of_report_id,
        geospatial_assessment=geo_assessment.model_dump(mode="json"),
        criticality_score=criticality.score,
        priority_level=criticality.priority_level.value,
        criticality_confidence=criticality.confidence,
        criticality_insufficient_data=criticality.insufficient_data,
        criticality_breakdown=criticality.model_dump(mode="json"),
        verification_status=VerificationStatus.UNVERIFIED.value,
        provenance=DataProvenance.ESTIMATED.value,
        version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(report)
    try:
        await session.flush()

        await append_audit_record(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            action="visual.report_submitted",
            resource_type="visual_report",
            resource_id=str(report.id),
            district_code=district.code,
            provenance=DataProvenance.ESTIMATED,
            payload={
                "cluster_id": str(convergence.cluster.id),
                "ai_status": cv_result.inference_status.value,
                "ai_category": cv_result.predicted_category.value,
                "ai_confidence": cv_result.confidence,
                "criticality_score": criticality.score,
                "priority_level": criticality.priority_level.value,
                "is_probable_duplicate": convergence.is_probable_duplicate,
                "image_sha256": sanitized.sha256,
            },
        )
        priority_sev = {
            "P0": EventSeverity.CRITICAL,
            "P1": EventSeverity.HIGH,
            "P2": EventSeverity.WARNING,
            "P3": EventSeverity.INFO,
        }
        vis_evt = await enqueue_domain_event(
            session,
            event_type="visual.incident_submitted",
            district_code=district.code,
            aggregate_type="visual_report",
            aggregate_id=str(report.id),
            severity=priority_sev.get(criticality.priority_level.value, EventSeverity.WARNING),
            provenance=DataProvenance.ESTIMATED,
            correlation_id=getattr(request.state, "request_id", None),
            actor_user_id=actor.id,
            payload={
                "report_id": str(report.id),
                "cluster_id": str(convergence.cluster.id),
                "settlement_code": resolved_settlement,
                "priority_level": criticality.priority_level.value,
                "criticality_score": criticality.score,
                "ai_predicted_category": cv_result.predicted_category.value,
                "is_probable_duplicate": convergence.is_probable_duplicate,
            },
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        delete_sanitized_image(
            stored_media.key,
            backend=stored_media.backend,
            bucket=stored_media.bucket,
        )
        raced = (
            await session.execute(
                select(VisualReport).where(
                    VisualReport.reporter_user_id == actor_id,
                    VisualReport.idempotency_key == idem_key,
                )
            )
        ).scalar_one_or_none()
        if raced is not None:
            response.status_code = status.HTTP_200_OK
            return _to_report_response(raced, idempotent_replay=True)
        raise

    operational_broker.notify(district.code, vis_evt.sequence_no)
    await session.refresh(report)

    response.status_code = status.HTTP_201_CREATED
    return _to_report_response(report, idempotent_replay=False)


@router.get("/districts/{district_code}/clusters", response_model=list[VisualClusterResponse])
async def list_visual_clusters(
    district_code: str,
    mine_only: bool = Query(default=False),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[VisualClusterResponse]:
    assert_district_scope(actor, district_code)

    priority_order = case(
        (VisualIncidentCluster.priority_level == PriorityLevel.P0.value, 0),
        (VisualIncidentCluster.priority_level == PriorityLevel.P1.value, 1),
        (VisualIncidentCluster.priority_level == PriorityLevel.P2.value, 2),
        else_=3,
    )
    clusters = list(
        (
            await session.execute(
                select(VisualIncidentCluster)
                .where(VisualIncidentCluster.district_code == district_code)
                .order_by(
                    priority_order.asc(),
                    desc(VisualIncidentCluster.max_criticality_score),
                    desc(VisualIncidentCluster.updated_at),
                )
            )
        )
        .scalars()
        .all()
    )
    if not clusters:
        return []

    cluster_ids = [c.id for c in clusters]
    rep_stmt = (
        select(VisualReport)
        .where(VisualReport.cluster_id.in_(cluster_ids))
        .order_by(desc(VisualReport.created_at))
    )
    # Citizens only retrieve their own submitted photos for privacy
    if actor.role_enum == UserRole.CITIZEN or mine_only:
        rep_stmt = rep_stmt.where(VisualReport.reporter_user_id == actor.id)

    reports = list((await session.execute(rep_stmt)).scalars().all())
    reports_by_cluster: dict[uuid.UUID, list[VisualReport]] = {}
    for rep in reports:
        reports_by_cluster.setdefault(rep.cluster_id, []).append(rep)

    result: list[VisualClusterResponse] = []
    for c in clusters:
        c_reports = reports_by_cluster.get(c.id, [])
        if (actor.role_enum == UserRole.CITIZEN or mine_only) and not c_reports:
            continue
        result.append(_to_cluster_response(c, c_reports))
    return result


@router.get("/reports/{report_id}", response_model=VisualReportResponse)
async def get_visual_report(
    report_id: uuid.UUID,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> VisualReportResponse:
    report = await session.get(VisualReport, report_id)
    if report is None:
        raise AppError(
            code="visual_report_not_found",
            message=f"Visual report '{report_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, report.district_code)
    if actor.role_enum == UserRole.CITIZEN and report.reporter_user_id != actor.id:
        raise AppError(
            code="forbidden_visual_report_access",
            message="Citizens may only access their own submitted photographs.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return _to_report_response(report)


@router.get("/reports/{report_id}/image")
async def get_visual_report_image(
    report_id: uuid.UUID,
    mode: str = Query(default="proxy", pattern="^(proxy|presigned)$"),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Serve sanitized incident photograph strictly behind JWT auth, district scope, and RBAC."""
    report = await session.get(VisualReport, report_id)
    if report is None:
        raise AppError(
            code="visual_report_not_found",
            message=f"Visual report '{report_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, report.district_code)
    if actor.role_enum == UserRole.CITIZEN and report.reporter_user_id != actor.id:
        raise AppError(
            code="forbidden_image_access",
            message="You are not authorized to view this incident photograph.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    if mode == "presigned":
        if report.image_storage_backend != "s3":
            raise AppError(
                code="presigned_url_unavailable_for_local_storage",
                message="Presigned download URLs require S3 evidence storage; use mode=proxy.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        download_url, ttl = generate_presigned_image_url(
            report.image_storage_key,
            bucket=report.image_storage_bucket,
        )
        return JSONResponse(
            content={
                "report_id": str(report.id),
                "storage_backend": report.image_storage_backend,
                "download_url": download_url,
                "expires_in_seconds": ttl,
                "sha256": report.image_sha256,
            },
            headers={"Cache-Control": "no-store"},
        )

    jpeg_bytes = read_sanitized_image(
        report.image_storage_key,
        backend=report.image_storage_backend,
        bucket=report.image_storage_bucket,
    )
    return Response(
        content=jpeg_bytes,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/reports/{report_id}/verify", response_model=VisualReportResponse)
async def verify_visual_report(
    report_id: uuid.UUID,
    body: VisualReportVerifyRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> VisualReportResponse:
    """Human responder/commander verification gate (AI NEVER auto-verifies or dispatches)."""
    report = await session.get(VisualReport, report_id)
    if report is None:
        raise AppError(
            code="visual_report_not_found",
            message=f"Visual report '{report_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, report.district_code)

    now = datetime.now(UTC)
    verified_cat = (
        body.verified_category.value
        if body.verified_category
        else report.verified_category or report.ai_predicted_category
    )
    new_provenance = (
        DataProvenance.VERIFIED.value
        if body.verification_status == "responder_verified"
        else report.provenance
    )

    upd = await session.execute(
        update(VisualReport)
        .where(VisualReport.id == report.id, VisualReport.version == body.expected_version)
        .values(
            verification_status=body.verification_status,
            verified_category=verified_cat,
            provenance=new_provenance,
            verified_by_user_id=actor.id,
            verified_at=now,
            verification_notes=body.notes,
            version=VisualReport.version + 1,
            updated_at=now,
        )
    )
    if upd.rowcount == 0:
        raise AppError(
            code="concurrent_update_conflict",
            message=(
                f"Visual report '{report_id}' was updated concurrently. "
                "Refresh and retry with the latest version."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )

    cluster = await session.get(VisualIncidentCluster, report.cluster_id)
    linked_action_id: uuid.UUID | None = None
    if cluster is not None:
        cluster.verification_status = body.verification_status
        if body.verification_status == "responder_verified":
            cluster.provenance = DataProvenance.VERIFIED.value
            if verified_cat != VisualIncidentCategory.OTHER_UNKNOWN.value:
                cluster.primary_category = verified_cat
        history = list(cluster.evolution_history or [])
        history.append(
            {
                "timestamp": now.isoformat(),
                "event_type": f"human_{body.verification_status}",
                "summary": (
                    f"{actor.role_enum.value} marked {body.verification_status} "
                    f"(label={verified_cat}). {body.notes or ''}".strip()
                ),
                "actor_role": actor.role_enum.value,
            }
        )

        # Optional human-initiated creation of an OPEN OperationalAction (still requires approval)
        if body.create_operational_action and body.verification_status == "responder_verified":
            action = OperationalAction(
                district_code=report.district_code,
                settlement_code=report.settlement_code or "LS-KEYLONG",
                action_type="visual_incident_response",
                title=(
                    body.action_title
                    or f"Respond to verified {verified_cat.replace('_', ' ')} incident"
                ),
                description=(
                    f"Human-verified visual incident {report.id} "
                    f"(provisional {report.priority_level}, "
                    f"criticality {report.criticality_score}/100). "
                    f"{body.notes or ''}"
                ).strip(),
                status=ActionStatus.OPEN.value,
                provenance=DataProvenance.VERIFIED.value,
                created_by_user_id=actor.id,
                version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(action)
            await session.flush()
            session.add(
                ActionStatusHistory(
                    action_id=action.id,
                    from_status=None,
                    to_status=ActionStatus.OPEN.value,
                    actor_user_id=actor.id,
                    actor_role=actor.role_enum.value,
                    human_approval_confirmed=False,
                    notes=f"Opened from verified visual report {report.id}",
                    evidence={"visual_report_id": str(report.id), "cluster_id": str(cluster.id)},
                    created_at=now,
                )
            )
            linked_action_id = action.id
            cluster.linked_action_id = action.id
            history.append(
                {
                    "timestamp": now.isoformat(),
                    "event_type": "operational_action_opened",
                    "summary": (
                        f"Opened operational action '{action.title}' in OPEN status "
                        "(Commander approval required before dispatch)."
                    ),
                    "actor_role": actor.role_enum.value,
                }
            )

        cluster.evolution_history = history
        cluster.version += 1
        cluster.updated_at = now

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="visual.report_verified",
        resource_type="visual_report",
        resource_id=str(report.id),
        district_code=report.district_code,
        provenance=DataProvenance(new_provenance),
        payload={
            "verification_status": body.verification_status,
            "verified_category": verified_cat,
            "linked_action_id": str(linked_action_id) if linked_action_id else None,
        },
    )
    verify_evt = await enqueue_domain_event(
        session,
        event_type="visual.incident_verified",
        district_code=report.district_code,
        aggregate_type="visual_report",
        aggregate_id=str(report.id),
        severity=(
            EventSeverity.HIGH
            if body.verification_status == "responder_verified"
            else EventSeverity.INFO
        ),
        provenance=DataProvenance(new_provenance),
        actor_user_id=actor.id,
        payload={
            "report_id": str(report.id),
            "cluster_id": str(report.cluster_id),
            "verification_status": body.verification_status,
            "verified_category": verified_cat,
            "linked_action_id": str(linked_action_id) if linked_action_id else None,
        },
    )
    await session.commit()
    operational_broker.notify(report.district_code, verify_evt.sequence_no)
    await session.refresh(report)
    return _to_report_response(report)


@router.post("/clusters/{cluster_id}/assign", response_model=VisualClusterResponse)
async def assign_visual_cluster(
    cluster_id: uuid.UUID,
    body: VisualClusterAssignRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> VisualClusterResponse:
    cluster = await session.get(VisualIncidentCluster, cluster_id)
    if cluster is None:
        raise AppError(
            code="visual_cluster_not_found",
            message=f"Visual incident cluster '{cluster_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, cluster.district_code)

    assignee = await session.get(User, body.responder_user_id)
    if assignee is None or not assignee.is_active:
        raise AppError(
            code="assignee_not_found",
            message="Assigned responder account not found or inactive.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if assignee.role_enum == UserRole.CITIZEN:
        raise AppError(
            code="invalid_assignee_role",
            message="Only field responders, commanders, or admins can be assigned.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if assignee.role_enum != UserRole.ADMIN and assignee.district_code != cluster.district_code:
        raise AppError(
            code="assignee_out_of_district",
            message="Assigned responder does not belong to this operational district.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if cluster.version != body.expected_version:
        raise AppError(
            code="concurrent_update_conflict",
            message="Cluster was modified concurrently; refresh and retry.",
            status_code=status.HTTP_409_CONFLICT,
        )

    now = datetime.now(UTC)
    cluster.assigned_responder_id = assignee.id
    history = list(cluster.evolution_history or [])
    history.append(
        {
            "timestamp": now.isoformat(),
            "event_type": "responder_assigned",
            "summary": f"Assigned responder {assignee.full_name}. {body.note or ''}".strip(),
            "actor_role": actor.role_enum.value,
        }
    )
    cluster.evolution_history = history
    cluster.version += 1
    cluster.updated_at = now

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="visual.cluster_assigned",
        resource_type="visual_incident_cluster",
        resource_id=str(cluster.id),
        district_code=cluster.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={"assigned_responder_id": str(assignee.id)},
    )
    await session.commit()
    await session.refresh(cluster)

    reports = list(
        (
            await session.execute(
                select(VisualReport)
                .where(VisualReport.cluster_id == cluster.id)
                .order_by(desc(VisualReport.created_at))
            )
        )
        .scalars()
        .all()
    )
    return _to_cluster_response(cluster, reports)


@router.get("/dataset-export", response_model=DatasetExportResponse)
async def export_verified_visual_dataset(
    district_code: str = Query(default="IN-HP-LS"),
    actor: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> DatasetExportResponse:
    """Export privacy-stripped human-verified labels for future Himalayan CV training."""
    assert_district_scope(actor, district_code)
    rows = list(
        (
            await session.execute(
                select(VisualReport)
                .where(
                    VisualReport.district_code == district_code,
                    VisualReport.verification_status == VerificationStatus.RESPONDER_VERIFIED.value,
                    VisualReport.verified_category.is_not(None),
                )
                .order_by(desc(VisualReport.verified_at))
            )
        )
        .scalars()
        .all()
    )
    samples = [
        VerifiedDatasetSample(
            report_id=r.id,
            district_code=r.district_code,
            image_sha256=r.image_sha256,
            image_dhash=r.image_dhash,
            verified_category=VisualIncidentCategory(r.verified_category),
            ai_predicted_category=VisualIncidentCategory(r.ai_predicted_category),
            ai_confidence=r.ai_confidence,
            ai_model_name=r.ai_model_name,
            ai_model_version=r.ai_model_version,
            verified_at=r.verified_at or r.updated_at,
        )
        for r in rows
    ]
    return DatasetExportResponse(
        district_code=district_code,
        exported_at=datetime.now(UTC),
        sample_count=len(samples),
        privacy_notice=(
            "Contains only EXIF-scrubbed image hashes and responder-verified hazard labels. "
            "Reporter identities and free-text descriptions are excluded."
        ),
        samples=samples,
    )
