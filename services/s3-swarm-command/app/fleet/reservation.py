"""Concurrency-safe unit reservation with partial allocation for spillover chains."""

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
    """Raised when requested units cannot be satisfied from a base's subtype/chain capacity."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


@dataclass(frozen=True)
class AllocationRequest:
    base_id: str
    unit_type: str
    unit_subtype: str
    count: int
    chain: tuple[str, ...] = ()

    @property
    def effective_chain(self) -> tuple[str, ...]:
        return self.chain if self.chain else (self.unit_subtype,)


def parse_allocations(
    base_id: str,
    recommended_assets: RecommendedAssetsIn,
    *,
    primary_drone_subtype: str = "quadcopter",
    primary_personnel_subtype: str = "medic",
    spillover_chains: dict[str, list[str]] | None = None,
) -> list[AllocationRequest]:
    """Translate S6 recommended_assets into chain-aware allocation requests.

    When `spillover_chains` is provided, drones/personnel use their configured chain
    and equipment uses exact match unless an explicit multi-element chain exists for that
    subtype. When omitted, single-element primary chains are produced (Phase 6 behavior).
    """
    chains = spillover_chains or {}
    drone_chain = tuple(chains.get("drone") or [primary_drone_subtype])
    personnel_chain = tuple(chains.get("personnel") or [primary_personnel_subtype])
    equip_override = chains.get("equipment")

    allocations: list[AllocationRequest] = []
    if recommended_assets.drones > 0:
        allocations.append(
            AllocationRequest(
                base_id=base_id,
                unit_type="drone",
                unit_subtype=drone_chain[0],
                count=int(recommended_assets.drones),
                chain=drone_chain,
            )
        )
    if recommended_assets.personnel > 0:
        allocations.append(
            AllocationRequest(
                base_id=base_id,
                unit_type="personnel",
                unit_subtype=personnel_chain[0],
                count=int(recommended_assets.personnel),
                chain=personnel_chain,
            )
        )
    for eq in recommended_assets.equipment:
        eq_clean = str(eq).strip()
        if eq_clean:
            if equip_override and equip_override[0] == eq_clean:
                eq_chain = tuple(equip_override)
            else:
                eq_chain = (eq_clean,)
            allocations.append(
                AllocationRequest(
                    base_id=base_id,
                    unit_type="equipment",
                    unit_subtype=eq_chain[0],
                    count=1,
                    chain=eq_chain,
                )
            )
    return allocations


async def reserve_partial(
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    mission_id: uuid.UUID,
    base_id: str,
    unit_type: str,
    unit_subtype: str,
    count: int,
    max_unit_index: int = 1000,
) -> tuple[list[DroneReservation], int]:
    """Reserve up to `count` unused indices for (base_id, unit_type, unit_subtype).

    Does NOT raise FleetExhausted when capacity is insufficient — returns (rows, actual_count)
    where actual_count = min(count, available).
    """
    if count <= 0:
        return [], 0

    capacity = registry.capacity(base_id, unit_type, unit_subtype)
    if capacity <= 0:
        return [], 0

    # Caller may already hold get_reservation_lock() across commit; avoid non-reentrant deadlock.
    stmt = select(DroneReservation.unit_index).where(
        DroneReservation.base_id == base_id,
        DroneReservation.unit_type == unit_type,
        DroneReservation.unit_subtype == unit_subtype,
        DroneReservation.status == "reserved",
    )
    reserved_indices = set((await session.scalars(stmt)).all())
    available = max(0, capacity - len(reserved_indices))
    target = min(count, available)
    if target <= 0:
        return [], 0

    picked: list[int] = []
    upper = min(capacity, max_unit_index)
    for idx in range(1, upper + 1):
        if idx not in reserved_indices:
            picked.append(idx)
            if len(picked) == target:
                break

    if not picked:
        return [], 0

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
    return rows, len(rows)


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
    """Strict wrapper around reserve_partial (preserves Phase 6 contract)."""
    if count <= 0:
        return []

    if unit_type == "equipment" and not registry.has_subtype(base_id, unit_type, unit_subtype):
        raise FleetExhausted(f"missing equipment subtype {unit_subtype}")

    capacity = registry.capacity(base_id, unit_type, unit_subtype)
    if capacity <= 0:
        raise FleetExhausted(
            f"unknown_base_or_subtype: {base_id}:{unit_type}:{unit_subtype} capacity=0"
        )

    rows, allocated = await reserve_partial(
        session=session,
        registry=registry,
        mission_id=mission_id,
        base_id=base_id,
        unit_type=unit_type,
        unit_subtype=unit_subtype,
        count=count,
        max_unit_index=max_unit_index,
    )
    if allocated < count:
        raise FleetExhausted(
            f"needed {count} {unit_subtype} from {base_id}, only {allocated} available"
        )
    return rows
