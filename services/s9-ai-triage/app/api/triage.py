"""Read-only REST endpoints for S9 triage results."""

import uuid

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.schemas import TriageListResponse, TriageResultOut
from app.service import get_triage_by_incident_id, list_triage_results

router = APIRouter()


@router.get(
    "/api/v1/triage/{incident_id}",
    response_model=TriageResultOut,
    dependencies=[Depends(authorize(ModuleCode.M2_TRIAGE, AccessLevel.READ))],
)
async def get_triage_result(incident_id: uuid.UUID, request: Request) -> TriageResultOut:
    async with request.app.state.session_factory() as session:
        row = await get_triage_by_incident_id(session, incident_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Triage result not found for incident_id={incident_id}",
        )
    return TriageResultOut.model_validate(row)


@router.get(
    "/api/v1/triage",
    response_model=TriageListResponse,
    dependencies=[Depends(authorize(ModuleCode.M2_TRIAGE, AccessLevel.READ))],
)
async def get_triage_list(
    request: Request,
    triage_level: str | None = Query(default=None),
    response_tier: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> TriageListResponse:
    async with request.app.state.session_factory() as session:
        rows, total = await list_triage_results(
            session=session,
            triage_level=triage_level,
            response_tier=response_tier,
            limit=limit,
            offset=offset,
        )
    return TriageListResponse(
        items=[TriageResultOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
