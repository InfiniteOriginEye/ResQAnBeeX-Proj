"""Read-only REST endpoints for S6 dispatch decisions."""

import uuid

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.schemas import DispatchDecisionOut, DispatchListResponse
from app.service import get_dispatch_by_triage_id, list_dispatches

router = APIRouter()


# List endpoint declared before /{triage_result_id} to avoid path shadowing.
@router.get(
    "/api/v1/dispatch",
    response_model=DispatchListResponse,
    dependencies=[Depends(authorize(ModuleCode.M2_TRIAGE, AccessLevel.READ))],
)
async def get_dispatch_list(
    request: Request,
    decision: str | None = Query(default=None),
    incident_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DispatchListResponse:
    async with request.app.state.session_factory() as session:
        rows, total = await list_dispatches(
            session=session,
            decision=decision,
            incident_id=incident_id,
            limit=limit,
            offset=offset,
        )
    return DispatchListResponse(
        items=[DispatchDecisionOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/api/v1/dispatch/{triage_result_id}",
    response_model=DispatchDecisionOut,
    dependencies=[Depends(authorize(ModuleCode.M2_TRIAGE, AccessLevel.READ))],
)
async def get_dispatch_result(
    triage_result_id: uuid.UUID,
    request: Request,
) -> DispatchDecisionOut:
    async with request.app.state.session_factory() as session:
        row = await get_dispatch_by_triage_id(session, triage_result_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dispatch decision not found for triage_result_id={triage_result_id}",
        )
    return DispatchDecisionOut.model_validate(row)
