"""Review workflow REST endpoints (/api/v1/review/*) with strict Phase 28 RBAC."""

import uuid

from auth_guard import AccessLevel, ModuleCode, RoleCode, authorize, get_current_role, has_access
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from sqlalchemy import select

from app.api.auth import verify_api_key
from app.models import ReviewAction, ReviewRequest
from app.schemas import (
    ApproveRequest,
    EscalateRequest,
    RejectRequest,
    ReviewActionOut,
    ReviewHistoryResponse,
    ReviewMeResponse,
    ReviewQueueResponse,
    ReviewRequestOut,
)
from app.service import (
    InvalidEscalationTarget,
    InvalidTransition,
    ReviewNotFound,
    approve_review,
    escalate_review,
    list_reviews,
    reject_review,
    valid_escalation_targets,
)

router = APIRouter(prefix="/api/v1/review", tags=["review"])


@router.get(
    "/me",
    response_model=ReviewMeResponse,
    dependencies=[Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.READ))],
)
async def get_review_me(role: RoleCode = Depends(get_current_role)) -> ReviewMeResponse:
    """Return effective M3_APPROVAL capabilities for the caller's X-Role."""
    can_view = has_access(role, ModuleCode.M3_APPROVAL, AccessLevel.READ)
    can_write = has_access(role, ModuleCode.M3_APPROVAL, AccessLevel.WRITE)
    return ReviewMeResponse(
        role=role.value,
        can_view_queue=can_view,
        can_approve=can_write,
        can_reject=can_write,
        can_escalate=can_view,
        can_escalate_to=valid_escalation_targets(role),
        can_view_audit=has_access(role, ModuleCode.M11_AUDIT_XAI, AccessLevel.READ),
    )


@router.get(
    "/queue",
    response_model=ReviewQueueResponse,
    dependencies=[Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.READ))],
)
async def get_review_queue(
    request: Request,
    status_filter: str | None = Query(default=None, alias="status"),
    city: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    triage_method: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ReviewQueueResponse:
    async with request.app.state.session_factory() as session:
        rows, total, summary = await list_reviews(
            session,
            status_filter=status_filter,
            city=city,
            severity=severity,
            triage_method=triage_method,
            limit=limit,
            offset=offset,
        )
    return ReviewQueueResponse(
        items=[ReviewRequestOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        summary=summary,
    )


@router.get(
    "/{incident_id}",
    response_model=ReviewRequestOut,
    dependencies=[Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.READ))],
)
async def get_review_detail(incident_id: uuid.UUID, request: Request) -> ReviewRequestOut:
    async with request.app.state.session_factory() as session:
        row = await session.scalar(
            select(ReviewRequest)
            .where(ReviewRequest.incident_id == incident_id)
            .order_by(ReviewRequest.created_at.desc())
        )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review request not found for incident_id={incident_id}",
        )
    return ReviewRequestOut.model_validate(row)


@router.get(
    "/{incident_id}/history",
    response_model=ReviewHistoryResponse,
    dependencies=[Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.READ))],
)
async def get_review_history(incident_id: uuid.UUID, request: Request) -> ReviewHistoryResponse:
    async with request.app.state.session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(ReviewAction)
                    .where(ReviewAction.incident_id == incident_id)
                    .order_by(ReviewAction.created_at.asc(), ReviewAction.id.asc())
                )
            ).all()
        )
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review history not found for incident_id={incident_id}",
        )
    return ReviewHistoryResponse(
        incident_id=incident_id,
        items=[ReviewActionOut.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.post(
    "/{incident_id}/approve",
    response_model=ReviewRequestOut,
    dependencies=[Depends(verify_api_key)],
)
async def post_approve_review(
    incident_id: uuid.UUID,
    request: Request,
    payload: ApproveRequest | None = Body(default=None),
    role: RoleCode = Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.WRITE)),
) -> ReviewRequestOut:
    settings = request.app.state.settings
    notes = payload.notes if payload is not None else None
    async with request.app.state.session_factory() as session:
        try:
            row = await approve_review(
                incident_id,
                session,
                actor_role=role.value,
                notes=notes,
                publish_topic=settings.kafka_publish_topic,
            )
        except ReviewNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidTransition as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ReviewRequestOut.model_validate(row)


@router.post(
    "/{incident_id}/reject",
    response_model=ReviewRequestOut,
    dependencies=[Depends(verify_api_key)],
)
async def post_reject_review(
    incident_id: uuid.UUID,
    request: Request,
    payload: RejectRequest,
    role: RoleCode = Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.WRITE)),
) -> ReviewRequestOut:
    async with request.app.state.session_factory() as session:
        try:
            row = await reject_review(
                incident_id,
                session,
                actor_role=role.value,
                reason=payload.reason,
            )
        except ReviewNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidTransition as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ReviewRequestOut.model_validate(row)


@router.post(
    "/{incident_id}/escalate",
    response_model=ReviewRequestOut,
    dependencies=[Depends(verify_api_key)],
)
async def post_escalate_review(
    incident_id: uuid.UUID,
    request: Request,
    payload: EscalateRequest,
    role: RoleCode = Depends(authorize(ModuleCode.M3_APPROVAL, AccessLevel.READ)),
) -> ReviewRequestOut:
    async with request.app.state.session_factory() as session:
        try:
            row = await escalate_review(
                incident_id,
                session,
                actor_role=role,
                target_role_raw=payload.target_role,
                reason=payload.reason,
            )
        except InvalidEscalationTarget as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc
        except ReviewNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidTransition as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ReviewRequestOut.model_validate(row)
