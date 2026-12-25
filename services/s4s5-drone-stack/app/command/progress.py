"""S5 Progress tracker: updates mission_progress from drone.telemetry with throttling."""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.command.completer import auto_complete_mission
from app.command.dispatcher import build_progress_event
from app.metrics import DRONES_ARRIVED_TOTAL, MISSION_PROGRESS_EVENTS_PUBLISHED_TOTAL
from app.models import DispatchOrder, Drone, MissionProgress

logger = structlog.get_logger(__name__)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def handle_drone_telemetry_event(
    event: dict[str, Any],
    session: AsyncSession,
    *,
    publisher: Any | None = None,
    s3_client: Any | None = None,
    progress_topic: str = "mission.progress",
    auto_complete_on_arrival: bool = True,
    throttle_seconds: float = 10.0,
) -> MissionProgress | None:
    """Apply one flat `drone.telemetry` event to drone last_seen and mission_progress."""
    drone_id = str(event.get("drone_id") or "").strip()
    if not drone_id:
        raise ValueError("drone.telemetry missing required field: drone_id")

    now = datetime.now(UTC)
    drone = await session.get(Drone, drone_id)
    if drone is not None:
        drone.last_seen_at = now

    raw_mission_id = event.get("mission_id")
    if not raw_mission_id:
        await session.commit()
        return None

    mission_id = uuid.UUID(str(raw_mission_id))
    order = await session.scalar(
        select(DispatchOrder).where(DispatchOrder.mission_id == mission_id)
    )
    progress = await session.get(MissionProgress, mission_id)
    if order is None or progress is None:
        await session.commit()
        return None

    if order.status in ("completed", "recalled"):
        await session.commit()
        return progress

    status = str(event.get("status") or "flying").strip().lower()
    battery_raw = event.get("battery_pct")
    battery_pct = float(battery_raw) if battery_raw is not None else None
    ts_str = str(event.get("timestamp") or now.isoformat())

    # Build a fresh dict so SQLAlchemy detects JSON mutation reliably across dialects
    states: dict[str, Any] = {k: dict(v) for k, v in (progress.drone_states or {}).items()}
    entry = dict(
        states.get(drone_id)
        or {
            "status": status,
            "battery_pct": battery_pct,
            "last_telemetry_at": ts_str,
            "arrived": False,
            "lost": False,
        }
    )

    state_changed = False
    if status == "arrived" and not entry.get("arrived", False):
        entry["arrived"] = True
        progress.drones_arrived += 1
        DRONES_ARRIVED_TOTAL.labels(mission_id=str(mission_id)).inc()
        state_changed = True

    if battery_pct is not None and battery_pct < 10.0 and not entry.get("lost", False):
        entry["lost"] = True
        progress.drones_lost += 1
        state_changed = True

    entry["status"] = "arrived" if entry.get("arrived") else status
    entry["battery_pct"] = battery_pct
    entry["last_telemetry_at"] = ts_str
    states[drone_id] = entry

    progress.drone_states = states
    progress.last_updated_at = now
    if progress.drones_expected > 0:
        progress.pct_complete = round(
            min(100.0, (progress.drones_arrived / progress.drones_expected) * 100.0), 2
        )

    if order.status == "dispatched" and status in ("launched", "flying"):
        order.status = "in_flight"

    all_arrived = (
        progress.drones_expected > 0 and progress.drones_arrived >= progress.drones_expected
    )
    if all_arrived and order.status not in ("completed", "recalled"):
        order.status = "arrived"

    # Throttle progress publications unless arrival/loss/completion changed state
    last_pub = _utc(progress.last_published_at)
    should_publish = (
        state_changed or last_pub is None or (now - last_pub).total_seconds() >= throttle_seconds
    )
    if should_publish:
        progress.last_published_at = now

    await session.commit()

    if all_arrived and auto_complete_on_arrival and s3_client is not None:
        await auto_complete_mission(order, session, s3_client=s3_client, reason="drones_arrived")
        should_publish = True  # always publish final pct=100 progress

    if should_publish and publisher is not None:
        ok = bool(await publisher.publish(progress_topic, build_progress_event(progress)))
        if ok:
            MISSION_PROGRESS_EVENTS_PUBLISHED_TOTAL.inc()

    return progress
