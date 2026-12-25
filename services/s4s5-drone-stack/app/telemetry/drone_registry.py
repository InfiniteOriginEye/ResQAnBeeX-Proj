"""S4 Drone Registry helpers (register/upsert, auto-register, status updates)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import DRONES_REGISTERED_TOTAL
from app.models import Drone


async def register_or_update_drone(
    session: AsyncSession,
    *,
    drone_id: str,
    model: str,
    base_id: str,
    capabilities: dict[str, Any] | None = None,
) -> tuple[Drone, bool]:
    """Upsert a drone row; returns (drone, created)."""
    existing = await session.get(Drone, drone_id)
    now = datetime.now(UTC)
    if existing is None:
        drone = Drone(
            id=drone_id,
            model=model,
            base_id=base_id,
            capabilities=dict(capabilities or {}),
            status="idle",
            registered_at=now,
            last_seen_at=None,
        )
        session.add(drone)
        await session.commit()
        await session.refresh(drone)
        DRONES_REGISTERED_TOTAL.inc()
        return drone, True

    existing.model = model
    existing.base_id = base_id
    existing.capabilities = dict(capabilities or {})
    await session.commit()
    await session.refresh(existing)
    return drone_or(existing), False


def drone_or(drone: Drone) -> Drone:
    return drone


async def ensure_drone_exists(
    session: AsyncSession,
    *,
    drone_id: str,
    base_id: str = "unknown",
    model: str = "auto-registered",
) -> tuple[Drone, bool]:
    """Ensure a drone row exists (without committing caller's transaction)."""
    existing = await session.get(Drone, drone_id)
    if existing is not None:
        return existing, False
    now = datetime.now(UTC)
    drone = Drone(
        id=drone_id,
        model=model,
        base_id=base_id,
        capabilities={},
        status="idle",
        registered_at=now,
        last_seen_at=None,
    )
    session.add(drone)
    DRONES_REGISTERED_TOTAL.inc()
    return drone, True


async def set_drones_status(
    session: AsyncSession,
    drone_ids: list[str],
    status: str,
) -> None:
    if not drone_ids:
        return
    rows = list((await session.scalars(select(Drone).where(Drone.id.in_(drone_ids)))).all())
    for row in rows:
        row.status = status
