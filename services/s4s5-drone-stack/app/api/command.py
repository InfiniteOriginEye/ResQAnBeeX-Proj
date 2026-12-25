"""S5 Command endpoints: manual dispatch, recall, orders, and progress."""

import uuid
from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select

from app.api.auth import verify_api_key
from app.command.dispatcher import create_dispatch_order, refresh_active_missions_gauge
from app.metrics import DISPATCHES_FAILED_TOTAL
from app.models import DispatchOrder, Drone, MissionProgress
from app.schemas import (
    DispatchOrderListResponse,
    DispatchOrderOut,
    DroneProgressState,
    ManualDispatchRequest,
    MissionProgressOut,
    RecallRequest,
    RecallResponse,
)
from app.telemetry.drone_registry import set_drones_status

router = APIRouter(prefix="/api/v1/command", tags=["command"])


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@router.post(
    "/dispatch",
    response_model=DispatchOrderOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.WRITE)),
    ],
)
async def manual_dispatch(request: Request, payload: ManualDispatchRequest) -> DispatchOrderOut:
    settings = request.app.state.settings
    s3_client = request.app.state.s3_client

    exists = await s3_client.mission_exists(payload.mission_id)
    if exists is False:
        DISPATCHES_FAILED_TOTAL.labels(reason="mission_not_found").inc()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Mission {payload.mission_id} not found in S3",
        )

    topic = (
        settings.nats_publish_subject_progress
        if settings.event_bus_mode == "nats"
        else settings.kafka_publish_topic_progress
    )
    async with request.app.state.session_factory() as session:
        existing_order = await session.scalar(
            select(DispatchOrder).where(DispatchOrder.mission_id == payload.mission_id)
        )
        if existing_order is not None:
            DISPATCHES_FAILED_TOTAL.labels(reason="already_dispatched").inc()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Mission {payload.mission_id} already dispatched",
            )
        if payload.drone_ids:
            found = set(
                (
                    await session.scalars(select(Drone.id).where(Drone.id.in_(payload.drone_ids)))
                ).all()
            )
            missing = [d for d in payload.drone_ids if d not in found]
            if missing:
                DISPATCHES_FAILED_TOTAL.labels(reason="unknown_drone").inc()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Unknown drone(s): {', '.join(missing)}",
                )

        order, _created = await create_dispatch_order(
            session,
            mission_id=payload.mission_id,
            drone_ids=payload.drone_ids,
            publisher=request.app.state.publisher,
            progress_topic=topic,
            auto_create_drones=False,
        )
    return DispatchOrderOut.model_validate(order)


@router.post(
    "/recall",
    response_model=RecallResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.WRITE)),
    ],
)
async def recall_mission(request: Request, payload: RecallRequest) -> RecallResponse:
    async with request.app.state.session_factory() as session:
        order = await session.scalar(
            select(DispatchOrder).where(DispatchOrder.mission_id == payload.mission_id)
        )
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No dispatch order found for mission {payload.mission_id}",
            )
        now = datetime.now(UTC)
        drone_ids = list(order.drone_ids or [])
        order.status = "recalled"
        order.recalled_at = now
        order.recalled_reason = payload.reason
        await set_drones_status(session, drone_ids, "idle")
        await session.commit()
        await refresh_active_missions_gauge(session)
    return RecallResponse(recalled=True, drone_count=len(drone_ids))


@router.get(
    "/orders",
    response_model=DispatchOrderListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def list_orders(
    request: Request,
    mission_id: uuid.UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    since: datetime | None = Query(default=None),
) -> DispatchOrderListResponse:
    conds = []
    if mission_id is not None:
        conds.append(DispatchOrder.mission_id == mission_id)
    if status_filter:
        conds.append(DispatchOrder.status == status_filter)
    if since is not None:
        conds.append(DispatchOrder.created_at >= _utc(since))

    async with request.app.state.session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(DispatchOrder).where(*conds).order_by(DispatchOrder.created_at.desc())
                )
            ).all()
        )
    return DispatchOrderListResponse(
        items=[DispatchOrderOut.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.get(
    "/orders/{order_id}",
    response_model=DispatchOrderOut,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_order(request: Request, order_id: uuid.UUID) -> DispatchOrderOut:
    async with request.app.state.session_factory() as session:
        order = await session.get(DispatchOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return DispatchOrderOut.model_validate(order)


@router.get(
    "/progress/{mission_id}",
    response_model=MissionProgressOut,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_progress(request: Request, mission_id: uuid.UUID) -> MissionProgressOut:
    async with request.app.state.session_factory() as session:
        progress = await session.get(MissionProgress, mission_id)
    if progress is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Progress not found")

    states_out: list[DroneProgressState] = []
    for d_id, raw in sorted((progress.drone_states or {}).items()):
        ts_raw = raw.get("last_telemetry_at")
        parsed_ts = None
        if ts_raw:
            try:
                parsed_ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            except ValueError:
                parsed_ts = None
        states_out.append(
            DroneProgressState(
                drone_id=d_id,
                status=str(raw.get("status", "unknown")),
                battery_pct=raw.get("battery_pct"),
                last_telemetry_at=parsed_ts,
            )
        )

    return MissionProgressOut(
        mission_id=progress.mission_id,
        dispatch_order_id=progress.dispatch_order_id,
        drones_expected=progress.drones_expected,
        drones_arrived=progress.drones_arrived,
        drones_lost=progress.drones_lost,
        pct_complete=round(float(progress.pct_complete), 2),
        current_eta_seconds=progress.current_eta_seconds,
        last_updated_at=progress.last_updated_at,
        drone_states=states_out,
    )
