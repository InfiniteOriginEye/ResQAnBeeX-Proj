"""S4 Telemetry ingestion: validate, persist (no dedupe), publish flat drone.telemetry."""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import TELEMETRY_EVENTS_PUBLISHED_TOTAL, TELEMETRY_RECEIVED_TOTAL
from app.models import Drone, TelemetryEvent
from app.schemas import TelemetryIn
from app.telemetry.drone_registry import ensure_drone_exists

logger = structlog.get_logger(__name__)


class UnknownDroneError(Exception):
    """Raised when telemetry arrives for an unregistered drone and auto-register is disabled."""


async def ingest_telemetry(
    payload: TelemetryIn,
    session: AsyncSession,
    *,
    publisher: Any,
    telemetry_topic: str = "drone.telemetry",
    auto_register_on_unknown: bool = True,
) -> tuple[TelemetryEvent, bool, str | None]:
    """Persist telemetry row and publish flat `drone.telemetry` event.

    By design, telemetry POSTs are NOT deduplicated (high-volume append-only stream).
    Returns (row, published_to_bus, warning).
    """
    now = datetime.now(UTC)
    warning: str | None = None

    drone = await session.get(Drone, payload.drone_id)
    if drone is None:
        if not auto_register_on_unknown:
            raise UnknownDroneError(f"Unknown drone_id: {payload.drone_id}")
        drone, _ = await ensure_drone_exists(session, drone_id=payload.drone_id)
        warning = "auto_registered"

    drone.last_seen_at = now
    event_id = uuid.uuid4()
    row = TelemetryEvent(
        id=event_id,
        drone_id=payload.drone_id,
        mission_id=payload.mission_id,
        timestamp=payload.timestamp,
        received_at=now,
        latitude=payload.latitude,
        longitude=payload.longitude,
        altitude_m=payload.altitude_m,
        battery_pct=payload.battery_pct,
        status=payload.status,
        sensor_data=dict(payload.sensor_data),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)

    TELEMETRY_RECEIVED_TOTAL.labels(drone_id=payload.drone_id).inc()

    bus_event: dict[str, Any] = {
        "event_id": str(row.id),
        "drone_id": row.drone_id,
        "mission_id": str(row.mission_id) if row.mission_id else None,
        "timestamp": row.timestamp.isoformat(),
        "received_at": row.received_at.isoformat(),
        "latitude": row.latitude,
        "longitude": row.longitude,
        "altitude_m": row.altitude_m,
        "battery_pct": row.battery_pct,
        "status": row.status,
        "sensor_data": dict(row.sensor_data),
        "drone_registered_at": drone.registered_at.isoformat(),
    }
    published = False
    if publisher is not None:
        published = bool(await publisher.publish(telemetry_topic, bus_event))
        if published:
            TELEMETRY_EVENTS_PUBLISHED_TOTAL.inc()

    logger.info(
        "s45.telemetry.ingested",
        event_id=str(row.id),
        drone_id=row.drone_id,
        mission_id=str(row.mission_id) if row.mission_id else None,
        status=row.status,
        published=published,
    )
    return row, published, warning
