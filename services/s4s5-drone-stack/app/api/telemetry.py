"""S4 Telemetry & Drone Registry endpoints."""

import uuid
from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select

from app.api.auth import verify_api_key
from app.models import Drone, TelemetryEvent
from app.schemas import (
    DroneListResponse,
    DroneOut,
    DroneRegisterRequest,
    TelemetryEventOut,
    TelemetryIn,
    TelemetryIngestResponse,
    TelemetryListResponse,
)
from app.telemetry.drone_registry import register_or_update_drone
from app.telemetry.ingestion import UnknownDroneError, ingest_telemetry

router = APIRouter(prefix="/api/v1", tags=["telemetry"])


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@router.post(
    "/telemetry",
    response_model=TelemetryIngestResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.WRITE)),
    ],
)
async def post_telemetry(request: Request, payload: TelemetryIn) -> TelemetryIngestResponse:
    settings = request.app.state.settings
    topic = (
        settings.nats_publish_subject_telemetry
        if settings.event_bus_mode == "nats"
        else settings.kafka_publish_topic_telemetry
    )
    async with request.app.state.session_factory() as session:
        try:
            row, published, warning = await ingest_telemetry(
                payload,
                session,
                publisher=request.app.state.publisher,
                telemetry_topic=topic,
                auto_register_on_unknown=settings.auto_register_on_unknown,
            )
        except UnknownDroneError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return TelemetryIngestResponse(
        event_id=row.id,
        received_at=row.received_at,
        published_to_bus=published,
        warning=warning,
    )


@router.get(
    "/telemetry",
    response_model=TelemetryListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def list_telemetry(
    request: Request,
    drone_id: str | None = Query(default=None),
    mission_id: uuid.UUID | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> TelemetryListResponse:
    conds = []
    if drone_id:
        conds.append(TelemetryEvent.drone_id == drone_id)
    if mission_id is not None:
        conds.append(TelemetryEvent.mission_id == mission_id)
    if since is not None:
        conds.append(TelemetryEvent.timestamp >= _utc(since))
    if until is not None:
        conds.append(TelemetryEvent.timestamp <= _utc(until))

    async with request.app.state.session_factory() as session:
        total = int(
            (await session.scalar(select(func.count(TelemetryEvent.id)).where(*conds))) or 0
        )
        rows = list(
            (
                await session.scalars(
                    select(TelemetryEvent)
                    .where(*conds)
                    .order_by(TelemetryEvent.timestamp.desc(), TelemetryEvent.received_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).all()
        )
    return TelemetryListResponse(
        items=[TelemetryEventOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/drones",
    response_model=DroneOut,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.WRITE)),
    ],
)
async def register_drone(request: Request, payload: DroneRegisterRequest) -> DroneOut:
    async with request.app.state.session_factory() as session:
        drone, _created = await register_or_update_drone(
            session,
            drone_id=payload.id,
            model=payload.model,
            base_id=payload.base_id,
            capabilities=payload.capabilities,
        )
    return DroneOut.model_validate(drone)


@router.get(
    "/drones",
    response_model=DroneListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def list_drones(
    request: Request,
    base_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
) -> DroneListResponse:
    conds = []
    if base_id:
        conds.append(Drone.base_id == base_id)
    if status_filter:
        conds.append(Drone.status == status_filter)
    async with request.app.state.session_factory() as session:
        rows = list(
            (await session.scalars(select(Drone).where(*conds).order_by(Drone.id.asc()))).all()
        )
    return DroneListResponse(
        items=[DroneOut.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.get(
    "/drones/{drone_id}",
    response_model=DroneOut,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_drone(request: Request, drone_id: str) -> DroneOut:
    async with request.app.state.session_factory() as session:
        drone = await session.get(Drone, drone_id)
    if drone is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drone not found")
    return DroneOut.model_validate(drone)
