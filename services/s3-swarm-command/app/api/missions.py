"""Read-only REST endpoints for S3 missions."""

import uuid

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.schemas import MissionListResponse, MissionOut
from app.service import get_mission_by_dispatch_id, get_mission_by_id, list_missions

router = APIRouter()


@router.get("/api/v1/missions", response_model=MissionListResponse)
async def get_missions_list(
    request: Request,
    mission_status: str | None = Query(default=None, alias="status"),
    incident_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> MissionListResponse:
    async with request.app.state.session_factory() as session:
        rows, total = await list_missions(
            session=session,
            status_filter=mission_status,
            incident_id=incident_id,
            limit=limit,
            offset=offset,
        )
    return MissionListResponse(
        items=[MissionOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/api/v1/missions/by-dispatch/{dispatch_decision_id}",
    response_model=MissionOut,
)
async def get_mission_by_dispatch(
    dispatch_decision_id: uuid.UUID,
    request: Request,
) -> MissionOut:
    async with request.app.state.session_factory() as session:
        row = await get_mission_by_dispatch_id(session, dispatch_decision_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mission not found for dispatch_decision_id={dispatch_decision_id}",
        )
    return MissionOut.model_validate(row)


@router.get("/api/v1/missions/{mission_id}", response_model=MissionOut)
async def get_mission(mission_id: uuid.UUID, request: Request) -> MissionOut:
    async with request.app.state.session_factory() as session:
        row = await get_mission_by_id(session, mission_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mission not found for id={mission_id}",
        )
    return MissionOut.model_validate(row)
