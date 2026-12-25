"""Full-snapshot fleet.state event builder for S3 reservations."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fleet.registry import FleetRegistry
from app.metrics import FLEET_STATE_BUILT_TOTAL
from app.models import DroneReservation
from app.schemas import FleetStateEvent


async def build_fleet_state_event(
    base_id: str,
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    mission_id: uuid.UUID,
    assigned_at: datetime | None = None,
    timestamp_override: datetime | None = None,
    reason: str = "mission_assigned",
) -> dict[str, Any]:
    """Build a flat full-snapshot fleet.state event for `base_id`.

    Includes every subtype configured in bases.yaml for `base_id` (zero counts included).
    Queries DroneReservation after session.flush() so pending updates in the same tx are reflected.
    """
    base = registry.get(base_id)
    reserved_by_subtype: dict[str, int] = {}
    if base is not None:
        for unit_type in sorted(base.fleet.keys()):
            for unit_subtype in sorted(base.fleet[unit_type].keys()):
                reserved_by_subtype[f"{unit_type}:{unit_subtype}"] = 0

    stmt = (
        select(
            DroneReservation.unit_type,
            DroneReservation.unit_subtype,
            func.count(DroneReservation.id),
        )
        .where(
            DroneReservation.base_id == base_id,
            DroneReservation.status == "reserved",
        )
        .group_by(DroneReservation.unit_type, DroneReservation.unit_subtype)
    )
    rows = (await session.execute(stmt)).all()
    for unit_type, unit_subtype, count in rows:
        reserved_by_subtype[f"{unit_type}:{unit_subtype}"] = int(count)

    ts = timestamp_override or assigned_at or datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    event = FleetStateEvent(
        event_id=uuid.uuid4(),
        base_id=base_id,
        reserved_by_subtype=reserved_by_subtype,
        reason=reason,  # type: ignore[arg-type]
        mission_id=mission_id,
        assigned_at=ts,
        occurred_at=ts,
    )
    FLEET_STATE_BUILT_TOTAL.labels(base_id=base_id).inc()
    return event.model_dump(mode="json")
