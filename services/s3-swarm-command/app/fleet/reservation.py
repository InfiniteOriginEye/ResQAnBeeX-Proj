"""Concurrency-safe unit reservation with strict Phase 6 primary-subtype allocation."""

import asyncio
import uuid
import weakref
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fleet.registry import FleetRegistry
from app.models import DroneReservation
from app.schemas import RecommendedAssetsIn

# Process-local asyncio locks scoped per running event loop, keyed by
# (base_id, unit_type, unit_subtype). Using WeakKeyDictionary avoids cross-loop errors
# in tests while preventing unbounded growth.
_LOOP_LOCKS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[tuple[str, str, str], asyncio.Lock]
] = weakref.WeakKeyDictionary()


def get_reservation_lock(base_id: str, unit_type: str, unit_subtype: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    bucket = _LOOP_LOCKS.setdefault(loop, {})
    key = (base_id, unit_type, unit_subtype)
    lock = bucket.get(key)
    if lock is None:
        lock = asyncio.Lock()
        bucket[key] = lock
    return lock


class FleetExhausted(Exception):
    """Raised when requested units cannot be satisfied from a base's strict subtype capacity."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


@dataclass(frozen=True)
class AllocationRequest:
    base_id: str
    unit_type: str
    unit_subtype: str
    count: int


def parse_allocations(
    base_id: str,
    recommended_assets: RecommendedAssetsIn,
    *,
    primary_drone_subtype: str = "quadcopter",
    primary_personnel_subtype: str = "medic",
) -> list[AllocationRequest]:
    """Translate S6 recommended_assets into strict primary-subtype allocation requests.

    Phase 6 policy: drones use `primary_drone_subtype`, personnel use
    `primary_personnel_subtype`, and equipment reserves 1 unit per listed subtype.
    No spillover to secondary subtypes occurs in Phase 6.
    """
    allocations: list[AllocationRequest] = []
    if recommended_assets.drones > 0:
        allocations.append(
            AllocationRequest(
                base_id=base_id,
                unit_type="drone",
                unit_subtype=primary_drone_subtype,
                count=int(recommended_assets.drones),
            )
        )
    if recommended_assets.personnel > 0:
        allocations.append(
            AllocationRequest(
                base_id=base_id,
                unit_type="personnel",
                unit_subtype=primary_personnel_subtype,
                count=int(recommended_assets.personnel),
            )
        )
    for eq in recommended_assets.equipment:
        eq_clean = str(eq).strip()
        if eq_clean:
            allocations.append(
                AllocationRequest(
                    base_id=base_id,
                    unit_type="equipment",
                    unit_subtype=eq_clean,
                    count=1,
                )
            )
    return allocations


async def reserve_units(
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    mission_id: uuid.UUID,
    base_id: str,
    unit_type: str,
    unit_subtype: str,
    count: int,
    max_unit_index: int = 1000,
) -> list[DroneReservation]:
    """Reserve `count` unused indices for (base_id, unit_type, unit_subtype) in current tx."""
    if count <= 0:
        return []

    if unit_type == "equipment" and not registry.has_subtype(base_id, unit_type, unit_subtype):
        raise FleetExhausted(f"missing equipment subtype {unit_subtype}")

    capacity = registry.capacity(base_id, unit_type, unit_subtype)
    if capacity <= 0:
        raise FleetExhausted(
            f"unknown_base_or_subtype: {base_id}:{unit_type}:{unit_subtype} capacity=0"
        )

    # Caller may already hold get_reservation_lock() across commit; avoid non-reentrant deadlock.
    stmt = select(DroneReservation.unit_index).where(
        DroneReservation.base_id == base_id,
        DroneReservation.unit_type == unit_type,
        DroneReservation.unit_subtype == unit_subtype,
        DroneReservation.status == "reserved",
    )
    reserved_indices = set((await session.scalars(stmt)).all())
    available = capacity - len(reserved_indices)
    if count > available:
        raise FleetExhausted(
            f"needed {count} {unit_subtype} from {base_id}, only {available} available"
        )

    picked: list[int] = []
    upper = min(capacity, max_unit_index)
    for idx in range(1, upper + 1):
        if idx not in reserved_indices:
            picked.append(idx)
            if len(picked) == count:
                break

    if len(picked) < count:
        raise FleetExhausted(
            f"needed {count} {unit_subtype} from {base_id}, "
            f"only {len(picked)} indices available below max_unit_index={max_unit_index}"
        )

    now = datetime.now(UTC)
    rows = [
        DroneReservation(
            id=uuid.uuid4(),
            mission_id=mission_id,
            base_id=base_id,
            unit_type=unit_type,
            unit_subtype=unit_subtype,
            unit_index=idx,
            status="reserved",
            reserved_at=now,
        )
        for idx in picked
    ]
    session.add_all(rows)
    await session.flush()
    return rows
