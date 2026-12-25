"""Tests for apply_fleet_state (apply, duplicate, stale, newer, tie, drift, negative clamp)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.integration.evaluator import _effective_available
from app.metrics import FLEET_STATE_DUPLICATE_TOTAL, FLEET_STATE_STALE_TOTAL
from app.models import FleetStateProcessed, Resource
from app.schemas import FleetStateIn, S3FleetStateSnapshot
from app.service_fleet_state import (
    apply_bootstrap_snapshot,
    apply_fleet_state,
    deterministic_bootstrap_event_id,
)


def _event(
    base_id: str = "base-delhi-01",
    assigned_at: datetime | None = None,
    reserved: dict[str, int] | None = None,
    event_id: uuid.UUID | None = None,
) -> FleetStateIn:
    ts = assigned_at or datetime.now(UTC)
    return FleetStateIn(
        event_id=event_id or uuid.uuid4(),
        base_id=base_id,
        reserved_by_subtype=reserved
        or {"drone:quadcopter": 3, "personnel:medic": 5, "equipment:water_pump": 1},
        reason="mission_assigned",
        mission_id=uuid.uuid4(),
        assigned_at=ts,
        occurred_at=ts,
    )


async def test_apply_duplicate_stale_newer_tie_and_drift(seeded_factory):
    t0 = datetime.now(UTC) - timedelta(minutes=10)
    e1 = _event(assigned_at=t0, reserved={"drone:quadcopter": 3, "equipment:nonexistent": 2})

    async with seeded_factory() as s1:
        assert await apply_fleet_state(e1, s1, bus="kafka") is True

    async with seeded_factory() as check:
        quad = await check.scalar(
            select(Resource).where(
                Resource.base_id == "base-delhi-01",
                Resource.resource_type == "drone",
                Resource.resource_subtype == "quadcopter",
            )
        )
    assert quad is not None and quad.reserved_quantity == 3

    # Duplicate event_id
    dup_before = FLEET_STATE_DUPLICATE_TOTAL.labels(bus="kafka")._value.get()
    async with seeded_factory() as s2:
        assert await apply_fleet_state(e1, s2, bus="kafka") is False
    assert FLEET_STATE_DUPLICATE_TOTAL.labels(bus="kafka")._value.get() == dup_before + 1

    # Stale timestamp
    stale_before = FLEET_STATE_STALE_TOTAL.labels(base_id="base-delhi-01")._value.get()
    async with seeded_factory() as s3:
        assert (
            await apply_fleet_state(
                _event(assigned_at=t0 - timedelta(seconds=30), reserved={"drone:quadcopter": 9}),
                s3,
                bus="kafka",
            )
            is False
        )
    assert FLEET_STATE_STALE_TOTAL.labels(base_id="base-delhi-01")._value.get() == stale_before + 1

    # Exact timestamp tie with deterministic event_id tie-breaking (UUID comparison)
    tie_ts = t0 + timedelta(seconds=120)
    id_low = uuid.UUID("11111111-1111-1111-1111-111111111111")
    id_mid = uuid.UUID("55555555-5555-5555-5555-555555555555")
    id_high = uuid.UUID("99999999-9999-9999-9999-999999999999")

    async with seeded_factory() as s4:
        assert (
            await apply_fleet_state(
                _event(event_id=id_mid, assigned_at=tie_ts, reserved={"drone:quadcopter": 4}),
                s4,
                bus="kafka",
            )
            is True
        )
    async with seeded_factory() as s4b:
        assert (
            await apply_fleet_state(
                _event(event_id=id_low, assigned_at=tie_ts, reserved={"drone:quadcopter": 8}),
                s4b,
                bus="kafka",
            )
            is False
        )
    async with seeded_factory() as s4c:
        assert (
            await apply_fleet_state(
                _event(event_id=id_high, assigned_at=tie_ts, reserved={"drone:quadcopter": 6}),
                s4c,
                bus="kafka",
            )
            is True
        )

    # Strictly newer timestamp ALWAYS applies regardless of smaller event_id
    id_tiny = uuid.UUID("00000000-0000-0000-0000-000000000001")
    async with seeded_factory() as s5:
        assert (
            await apply_fleet_state(
                _event(
                    event_id=id_tiny,
                    assigned_at=tie_ts + timedelta(seconds=60),
                    reserved={"drone:quadcopter": 15},  # > quantity=10 to test clamp
                ),
                s5,
                bus="kafka",
            )
            is True
        )

    async with seeded_factory() as check2:
        current_count = await check2.scalar(
            select(func.count(FleetStateProcessed.event_id)).where(
                FleetStateProcessed.base_id == "base-delhi-01",
                FleetStateProcessed.is_current.is_(True),
            )
        )
        total_count = await check2.scalar(select(func.count(FleetStateProcessed.event_id)))
        quad2 = await check2.scalar(
            select(Resource).where(
                Resource.base_id == "base-delhi-01",
                Resource.resource_type == "drone",
                Resource.resource_subtype == "quadcopter",
            )
        )
    assert current_count == 1 and total_count == 4
    assert quad2 is not None and quad2.reserved_quantity == 15
    assert _effective_available(quad2) == 0


async def test_apply_bootstrap_snapshot_source_and_deterministic_id(seeded_factory):
    snap_ts = datetime.now(UTC)
    snap = S3FleetStateSnapshot(
        base_id="base-delhi-01",
        reserved_by_subtype={"drone:quadcopter": 4, "personnel:medic": 2},
    )
    expected_id = deterministic_bootstrap_event_id("base-delhi-01", snap_ts)
    assert expected_id == deterministic_bootstrap_event_id("base-delhi-01", snap_ts)

    async with seeded_factory() as s1:
        assert await apply_bootstrap_snapshot(snap, snap_ts, s1) is True
    async with seeded_factory() as s2:
        assert await apply_bootstrap_snapshot(snap, snap_ts, s2) is False

    async with seeded_factory() as check:
        row = await check.get(FleetStateProcessed, expected_id)
    assert row is not None
    assert row.source == "bootstrap"
    assert row.is_current is True
