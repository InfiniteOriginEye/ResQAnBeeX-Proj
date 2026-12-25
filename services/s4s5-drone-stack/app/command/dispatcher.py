"""S5 Dispatcher: converts S3 mission.started events into dispatch orders and progress rows."""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import (
    ACTIVE_MISSIONS_GAUGE,
    DISPATCH_ORDERS_CREATED_TOTAL,
    MISSION_PROGRESS_EVENTS_PUBLISHED_TOTAL,
)
from app.models import DispatchOrder, MissionProgress
from app.telemetry.drone_registry import ensure_drone_exists, set_drones_status

logger = structlog.get_logger(__name__)


async def refresh_active_missions_gauge(session: AsyncSession) -> None:
    cnt = await session.scalar(
        select(func.count(DispatchOrder.id)).where(
            DispatchOrder.status.in_(["dispatched", "in_flight"])
        )
    )
    ACTIVE_MISSIONS_GAUGE.set(int(cnt or 0))


def extract_drone_ids_from_assignments(assignments: list[dict[str, Any]] | None) -> list[str]:
    """Filter S3 assignments strictly to drone units (ignoring personnel/equipment)."""
    drone_ids: list[str] = []
    for item in assignments or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("unit_type", "")).strip().lower() != "drone":
            continue
        unit_id = str(item.get("unit_id", "")).strip()
        if unit_id and unit_id not in drone_ids:
            drone_ids.append(unit_id)
    return drone_ids


def build_progress_event(progress: MissionProgress) -> dict[str, Any]:
    """Flat `mission.progress` event payload (no `{event, data}` wrapper)."""
    return {
        "mission_id": str(progress.mission_id),
        "dispatch_order_id": str(progress.dispatch_order_id),
        "drones_expected": progress.drones_expected,
        "drones_arrived": progress.drones_arrived,
        "drones_lost": progress.drones_lost,
        "pct_complete": round(float(progress.pct_complete), 2),
        "current_eta_seconds": progress.current_eta_seconds,
        "last_updated_at": progress.last_updated_at.isoformat(),
    }


async def create_dispatch_order(
    session: AsyncSession,
    *,
    mission_id: uuid.UUID,
    drone_ids: list[str],
    base_id: str = "unknown",
    eta_seconds: int | None = None,
    publisher: Any | None = None,
    progress_topic: str = "mission.progress",
    auto_create_drones: bool = True,
) -> tuple[DispatchOrder, bool]:
    """Create DispatchOrder + MissionProgress atomically; returns (order, created)."""
    existing = await session.scalar(
        select(DispatchOrder).where(DispatchOrder.mission_id == mission_id)
    )
    if existing is not None:
        return existing, False

    now = datetime.now(UTC)
    if auto_create_drones:
        for drone_id in drone_ids:
            await ensure_drone_exists(session, drone_id=drone_id, base_id=base_id)
        await session.flush()

    order = DispatchOrder(
        id=uuid.uuid4(),
        mission_id=mission_id,
        drone_ids=list(drone_ids),
        status="dispatched",
        created_at=now,
        dispatched_at=now,
    )
    expected = len(drone_ids)
    drone_states: dict[str, Any] = {
        d_id: {
            "status": "dispatched",
            "battery_pct": None,
            "last_telemetry_at": None,
            "arrived": False,
            "lost": False,
        }
        for d_id in drone_ids
    }
    progress = MissionProgress(
        mission_id=mission_id,
        dispatch_order_id=order.id,
        drones_expected=expected,
        drones_arrived=0,
        drones_lost=0,
        pct_complete=100.0 if expected == 0 else 0.0,
        current_eta_seconds=eta_seconds,
        drone_states=drone_states,
        last_published_at=now,
        last_updated_at=now,
    )
    session.add_all([order, progress])
    await set_drones_status(session, drone_ids, "busy")

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(
            select(DispatchOrder).where(DispatchOrder.mission_id == mission_id)
        )
        if existing is not None:
            return existing, False
        raise

    await session.refresh(order)
    DISPATCH_ORDERS_CREATED_TOTAL.inc()
    await refresh_active_missions_gauge(session)

    if publisher is not None:
        ok = bool(await publisher.publish(progress_topic, build_progress_event(progress)))
        if ok:
            MISSION_PROGRESS_EVENTS_PUBLISHED_TOTAL.inc()

    logger.info(
        "s45.command.dispatched",
        mission_id=str(mission_id),
        dispatch_order_id=str(order.id),
        drone_count=expected,
    )
    return order, True


async def handle_mission_started(
    event: dict[str, Any],
    session: AsyncSession,
    *,
    publisher: Any | None = None,
    progress_topic: str = "mission.progress",
) -> tuple[DispatchOrder, bool]:
    raw_id = event.get("id")
    if not raw_id:
        raise ValueError("mission.started missing required field: id")
    mission_id = uuid.UUID(str(raw_id))
    base_id = str(event.get("nearest_base") or "unknown")
    eta = event.get("estimated_arrival_seconds")
    eta_int = int(eta) if eta is not None else None
    drone_ids = extract_drone_ids_from_assignments(event.get("assignments"))
    return await create_dispatch_order(
        session,
        mission_id=mission_id,
        drone_ids=drone_ids,
        base_id=base_id,
        eta_seconds=eta_int,
        publisher=publisher,
        progress_topic=progress_topic,
        auto_create_drones=True,
    )
