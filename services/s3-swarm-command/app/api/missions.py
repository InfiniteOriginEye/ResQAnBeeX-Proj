"""Read-only REST endpoints for S3 missions."""

import uuid

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select

from app.events import compute_effective_timeout_at
from app.metrics import MISSION_EVENTS_QUERIED_TOTAL
from app.models import Mission, MissionEvent
from app.schemas import (
    MissionEventOut,
    MissionEventsListResponse,
    MissionEventsSummary,
    MissionListResponse,
    MissionOut,
)
from app.service import get_mission_by_dispatch_id, get_mission_by_id, list_missions

router = APIRouter()


def mission_to_out(mission, timeout_minutes: int) -> MissionOut:
    out = MissionOut.model_validate(mission)
    out.effective_timeout_at = compute_effective_timeout_at(mission, timeout_minutes)
    return out


@router.get(
    "/api/v1/missions",
    response_model=MissionListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_missions_list(
    request: Request,
    mission_status: str | None = Query(default=None, alias="status"),
    incident_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> MissionListResponse:
    timeout_minutes = request.app.state.settings.mission_timeout_minutes
    async with request.app.state.session_factory() as session:
        rows, total = await list_missions(
            session=session,
            status_filter=mission_status,
            incident_id=incident_id,
            limit=limit,
            offset=offset,
        )
    return MissionListResponse(
        items=[mission_to_out(r, timeout_minutes) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/api/v1/missions/by-dispatch/{dispatch_decision_id}",
    response_model=MissionOut,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_mission_by_dispatch(
    dispatch_decision_id: uuid.UUID,
    request: Request,
) -> MissionOut:
    timeout_minutes = request.app.state.settings.mission_timeout_minutes
    async with request.app.state.session_factory() as session:
        row = await get_mission_by_dispatch_id(session, dispatch_decision_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mission not found for dispatch_decision_id={dispatch_decision_id}",
        )
    return mission_to_out(row, timeout_minutes)


@router.get(
    "/api/v1/missions/{mission_id}/events",
    response_model=MissionEventsListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_mission_events(
    mission_id: uuid.UUID,
    request: Request,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None),
    actor: str | None = Query(default=None),
) -> MissionEventsListResponse:
    """Return chronological audit events for a mission with optional type/actor filters."""
    async with request.app.state.session_factory() as session:
        exists = await session.scalar(select(Mission.id).where(Mission.id == mission_id))
        if exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Mission not found",
            )

        conditions = [MissionEvent.mission_id == mission_id]
        if event_type is not None and event_type.strip():
            types = [part.strip() for part in event_type.split(",") if part.strip()]
            if types:
                conditions.append(MissionEvent.event_type.in_(types))
        if actor is not None and actor.strip():
            actors = [part.strip() for part in actor.split(",") if part.strip()]
            if actors:
                conditions.append(MissionEvent.actor.in_(actors))

        total = int(
            (await session.scalar(select(func.count(MissionEvent.id)).where(*conditions))) or 0
        )
        rows = list(
            (
                await session.scalars(
                    select(MissionEvent)
                    .where(*conditions)
                    .order_by(MissionEvent.created_at.asc(), MissionEvent.id.asc())
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
        )

        # Summary across all matching events (independent of pagination)
        first_at = await session.scalar(
            select(func.min(MissionEvent.created_at)).where(*conditions)
        )
        last_at = await session.scalar(select(func.max(MissionEvent.created_at)).where(*conditions))
        actor_rows = (
            await session.scalars(
                select(MissionEvent.actor)
                .where(*conditions)
                .distinct()
                .order_by(MissionEvent.actor)
            )
        ).all()

    MISSION_EVENTS_QUERIED_TOTAL.inc()
    return MissionEventsListResponse(
        mission_id=mission_id,
        total=total,
        limit=limit,
        offset=offset,
        summary=MissionEventsSummary(
            event_count=total,
            first_event_at=first_at,
            last_event_at=last_at,
            actors_seen=list(actor_rows),
        ),
        items=[MissionEventOut.model_validate(r) for r in rows],
    )


@router.get(
    "/api/v1/missions/{mission_id}",
    response_model=MissionOut,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_mission(mission_id: uuid.UUID, request: Request) -> MissionOut:
    timeout_minutes = request.app.state.settings.mission_timeout_minutes
    async with request.app.state.session_factory() as session:
        row = await get_mission_by_id(session, mission_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mission not found for id={mission_id}",
        )
    return mission_to_out(row, timeout_minutes)
