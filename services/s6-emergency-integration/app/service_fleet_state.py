"""Idempotent, timestamp-ordered fleet.state snapshot applier for S6."""

import uuid
from datetime import UTC, datetime

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import (
    FLEET_STATE_APPLIED_TOTAL,
    FLEET_STATE_DUPLICATE_TOTAL,
    FLEET_STATE_STALE_TOTAL,
    RESERVED_UNITS_GAUGE,
)
from app.models import FleetStateProcessed, Resource
from app.schemas import FleetStateIn, S3FleetStateSnapshot

logger = structlog.get_logger(__name__)

VALID_FLEET_STATE_SOURCES = frozenset({"event", "bootstrap"})
BOOTSTRAP_EVENT_NAMESPACE = uuid.UUID("a3b8c9d0-4e5f-4a1b-9c2d-7e8f9a0b1c2d")


def _to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def apply_fleet_state(
    event: FleetStateIn,
    session: AsyncSession,
    *,
    bus: str = "unknown",
    source: str = "event",
) -> bool:
    """Apply a full-snapshot fleet.state event atomically.

    Returns True when applied, False when skipped (duplicate event_id or stale assigned_at).
    """
    if source not in VALID_FLEET_STATE_SOURCES:
        raise ValueError(f"Invalid fleet_state_processed source: {source!r}")

    existing = await session.scalar(
        select(FleetStateProcessed).where(FleetStateProcessed.event_id == event.event_id)
    )
    if existing is not None:
        FLEET_STATE_DUPLICATE_TOTAL.labels(bus=bus).inc()
        logger.info("s6.fleet_state.duplicate", bus=bus, event_id=str(event.event_id))
        return False

    event_ts = _to_utc(event.assigned_at)
    current = await session.scalar(
        select(FleetStateProcessed).where(
            FleetStateProcessed.base_id == event.base_id,
            FleetStateProcessed.is_current.is_(True),
        )
    )
    if current is not None:
        current_ts = _to_utc(current.assigned_at)
        is_stale_ts = event_ts < current_ts
        is_tie_stale = event_ts == current_ts and str(event.event_id) <= str(current.event_id)
        if is_stale_ts or is_tie_stale:
            FLEET_STATE_STALE_TOTAL.labels(base_id=event.base_id).inc()
            logger.info(
                "s6.fleet_state.stale",
                base_id=event.base_id,
                event_id=str(event.event_id),
                event_assigned_at=event_ts.isoformat(),
                current_assigned_at=current_ts.isoformat(),
                tie_broken=is_tie_stale,
            )
            return False

    for composite_key, reserved_count in event.reserved_by_subtype.items():
        if ":" not in composite_key:
            logger.warning("s6.fleet_state.invalid_key", base_id=event.base_id, key=composite_key)
            continue
        unit_type, unit_subtype = composite_key.split(":", 1)
        count_int = max(0, int(reserved_count))
        result = await session.execute(
            update(Resource)
            .where(
                Resource.base_id == event.base_id,
                Resource.resource_type == unit_type,
                Resource.resource_subtype == unit_subtype,
            )
            .values(reserved_quantity=count_int, updated_at=datetime.now(UTC))
        )
        if (result.rowcount or 0) == 0:
            logger.warning(
                "s6.fleet_state.unknown_subtype",
                base_id=event.base_id,
                unit_type=unit_type,
                unit_subtype=unit_subtype,
            )
        else:
            RESERVED_UNITS_GAUGE.labels(
                base_id=event.base_id,
                unit_type=unit_type,
                unit_subtype=unit_subtype,
            ).set(count_int)

    if current is not None:
        current.is_current = False
        # Flush before inserting the next is_current=True row so uq_current_fleet_state holds.
        await session.flush()

    session.add(
        FleetStateProcessed(
            event_id=event.event_id,
            base_id=event.base_id,
            assigned_at=event_ts,
            is_current=True,
            source=source,
            applied_at=datetime.now(UTC),
        )
    )
    await session.commit()
    FLEET_STATE_APPLIED_TOTAL.labels(base_id=event.base_id).inc()
    logger.info(
        "s6.fleet_state.applied",
        base_id=event.base_id,
        event_id=str(event.event_id),
        mission_id=str(event.mission_id) if event.mission_id is not None else None,
        source=source,
    )
    return True


def deterministic_bootstrap_event_id(base_id: str, snapshot_at: datetime) -> uuid.UUID:
    """Deterministic UUIDv5 so re-applying the same S3 snapshot is idempotent."""
    ts = _to_utc(snapshot_at)
    return uuid.uuid5(BOOTSTRAP_EVENT_NAMESPACE, f"bootstrap:{base_id}:{ts.isoformat()}")


async def apply_bootstrap_snapshot(
    snapshot: S3FleetStateSnapshot,
    snapshot_at: datetime,
    session: AsyncSession,
) -> bool:
    """Apply a single base snapshot fetched from S3 GET /api/v1/fleet-state."""
    ts = _to_utc(snapshot_at)
    event = FleetStateIn(
        event_id=deterministic_bootstrap_event_id(snapshot.base_id, ts),
        base_id=snapshot.base_id,
        reserved_by_subtype=snapshot.reserved_by_subtype,
        reason="bootstrap",
        mission_id=None,
        assigned_at=ts,
        occurred_at=ts,
    )
    return await apply_fleet_state(event, session, bus="bootstrap", source="bootstrap")
