"""Authenticated POST lifecycle endpoints for mission state transitions and heartbeat."""

import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status

from app.api.auth import verify_api_key
from app.lifecycle import (
    InvalidTransition,
    LifecycleConflict,
    MissionNotFound,
    abort_mission,
    complete_mission,
    start_in_progress,
    touch_mission,
)
from app.schemas import (
    AbortMissionRequest,
    CompleteMissionRequest,
    MissionOut,
    StartInProgressRequest,
    TouchMissionRequest,
)

router = APIRouter()


@router.post(
    "/api/v1/missions/{mission_id}/complete",
    response_model=MissionOut,
    dependencies=[Depends(verify_api_key)],
)
async def complete_mission_endpoint(
    mission_id: uuid.UUID,
    request: Request,
    payload: CompleteMissionRequest | None = Body(default=None),
) -> MissionOut:
    reason = payload.completion_reason if payload is not None else "unspecified"
    settings = request.app.state.settings
    async with request.app.state.session_factory() as session:
        try:
            mission = await complete_mission(
                mission_id=mission_id,
                reason=reason,
                session=session,
                registry=request.app.state.fleet_registry,
                completed_topic=settings.kafka_publish_topic_mission_completed,
                fleet_state_topic=settings.kafka_publish_topic_fleet_state,
            )
        except MissionNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (InvalidTransition, LifecycleConflict) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return MissionOut.model_validate(mission)


@router.post(
    "/api/v1/missions/{mission_id}/abort",
    response_model=MissionOut,
    dependencies=[Depends(verify_api_key)],
)
async def abort_mission_endpoint(
    mission_id: uuid.UUID,
    request: Request,
    payload: AbortMissionRequest | None = Body(default=None),
) -> MissionOut:
    reason = payload.abort_reason if payload is not None else "unspecified"
    settings = request.app.state.settings
    async with request.app.state.session_factory() as session:
        try:
            mission = await abort_mission(
                mission_id=mission_id,
                reason=reason,
                session=session,
                registry=request.app.state.fleet_registry,
                aborted_topic=settings.kafka_publish_topic_mission_aborted,
                fleet_state_topic=settings.kafka_publish_topic_fleet_state,
            )
        except MissionNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (InvalidTransition, LifecycleConflict) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return MissionOut.model_validate(mission)


@router.post(
    "/api/v1/missions/{mission_id}/in-progress",
    response_model=MissionOut,
    dependencies=[Depends(verify_api_key)],
)
async def in_progress_endpoint(
    mission_id: uuid.UUID,
    request: Request,
    payload: StartInProgressRequest | None = Body(default=None),
) -> MissionOut:
    note = payload.note if payload is not None else None
    async with request.app.state.session_factory() as session:
        try:
            mission = await start_in_progress(mission_id=mission_id, session=session, note=note)
        except MissionNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (InvalidTransition, LifecycleConflict) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return MissionOut.model_validate(mission)


@router.post(
    "/api/v1/missions/{mission_id}/touch",
    response_model=MissionOut,
    dependencies=[Depends(verify_api_key)],
)
async def touch_endpoint(
    mission_id: uuid.UUID,
    request: Request,
    payload: TouchMissionRequest | None = Body(default=None),
) -> MissionOut:
    note = payload.note if payload is not None else None
    async with request.app.state.session_factory() as session:
        try:
            mission = await touch_mission(mission_id=mission_id, session=session, note=note)
        except MissionNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (InvalidTransition, LifecycleConflict) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return MissionOut.model_validate(mission)
