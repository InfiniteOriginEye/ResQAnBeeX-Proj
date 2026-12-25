"""Critical reservation concurrency, strict primary-subtype policy, and index tests."""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text

from app.fleet.registry import BaseInfo, FleetRegistry
from app.fleet.reservation import (
    FleetExhausted,
    get_reservation_lock,
    parse_allocations,
    reserve_units,
)
from app.models import DroneReservation
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeS1Client


async def test_partial_unique_index_exists_in_sqlite_schema(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT name, sql FROM sqlite_master "
                    "WHERE type='index' AND tbl_name='drone_reservations'"
                )
            )
        ).all()
    idx_map = {name: sql for name, sql in rows}
    assert "uq_reserved_unit" in idx_map
    assert "WHERE status = 'reserved'" in (idx_map["uq_reserved_unit"] or "")


async def test_single_and_sequential_reservations(db_session_factory, small_registry):
    _, factory = db_session_factory
    async with factory() as session:
        r1 = await reserve_units(
            session,
            small_registry,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            unit_subtype="quadcopter",
            count=4,
        )
        await session.commit()
        r2 = await reserve_units(
            session,
            small_registry,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            unit_subtype="quadcopter",
            count=4,
        )
        await session.commit()

    assert [r.unit_index for r in r1] == [1, 2, 3, 4]
    assert [r.unit_index for r in r2] == [5, 6, 7, 8]


async def test_exhausted_raises_fleet_exhausted(db_session_factory, small_registry):
    _, factory = db_session_factory
    async with factory() as session:
        with pytest.raises(FleetExhausted, match="needed 10 quadcopter"):
            await reserve_units(
                session,
                small_registry,
                mission_id=uuid.uuid4(),
                base_id="base-delhi-01",
                unit_type="drone",
                unit_subtype="quadcopter",
                count=10,
            )


async def test_concurrent_same_key_both_succeed_no_overlap(db_session_factory, small_registry):
    _, factory = db_session_factory

    async def _reserve():
        lock = get_reservation_lock("base-delhi-01", "drone", "quadcopter")
        # Acquire lock across reserve + commit in unit test to verify deterministic allocation
        async with factory() as session:
            async with lock:
                rows = await reserve_units(
                    session,
                    small_registry,
                    mission_id=uuid.uuid4(),
                    base_id="base-delhi-01",
                    unit_type="drone",
                    unit_subtype="quadcopter",
                    count=4,
                )
                await session.commit()
                return [r.unit_index for r in rows]

    a, b = await asyncio.gather(_reserve(), _reserve())
    assert len(set(a).intersection(b)) == 0
    assert sorted(a + b) == [1, 2, 3, 4, 5, 6, 7, 8]


async def test_concurrent_same_key_one_succeeds_one_exhausted(db_session_factory, small_registry):
    _, factory = db_session_factory

    async def _reserve():
        lock = get_reservation_lock("base-delhi-01", "drone", "quadcopter")
        async with factory() as session:
            async with lock:
                try:
                    rows = await reserve_units(
                        session,
                        small_registry,
                        mission_id=uuid.uuid4(),
                        base_id="base-delhi-01",
                        unit_type="drone",
                        unit_subtype="quadcopter",
                        count=6,
                    )
                    await session.commit()
                    return ("ok", [r.unit_index for r in rows])
                except FleetExhausted:
                    await session.rollback()
                    return ("exhausted", [])

    outcomes = await asyncio.gather(_reserve(), _reserve())
    statuses = sorted(o[0] for o in outcomes)
    assert statuses == ["exhausted", "ok"]


async def test_partial_batch_rollback_leaves_no_orphan_rows(db_session_factory, small_registry):
    _, factory = db_session_factory
    async with factory() as session:
        await reserve_units(
            session,
            small_registry,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            unit_subtype="quadcopter",
            count=3,
        )
        with pytest.raises(FleetExhausted):
            await reserve_units(
                session,
                small_registry,
                mission_id=uuid.uuid4(),
                base_id="base-delhi-01",
                unit_type="drone",
                unit_subtype="quadcopter",
                count=6,
            )
        await session.rollback()

    async with factory() as check_sess:
        count = await check_sess.scalar(select(func.count(DroneReservation.id)))
    assert count == 0


async def test_release_allows_index_reuse(db_session_factory, small_registry):
    _, factory = db_session_factory
    async with factory() as session:
        first = await reserve_units(
            session,
            small_registry,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            unit_subtype="quadcopter",
            count=2,
        )
        await session.commit()
        first[0].status = "released"
        first[0].released_at = datetime.now(UTC)
        await session.commit()

        second = await reserve_units(
            session,
            small_registry,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            unit_subtype="quadcopter",
            count=1,
        )
        await session.commit()
    assert second[0].unit_index == 1


async def test_strict_primary_does_not_spillover_when_disabled(db_session_factory):
    """Phase 18 policy reversal: strict-primary holds when S3_SPILLOVER_ENABLED=false."""
    _, factory = db_session_factory
    reg = FleetRegistry(
        {
            "base-delhi-01": BaseInfo(
                id="base-delhi-01",
                name="Delhi Strict Base",
                latitude=28.6139,
                longitude=77.2090,
                fleet={
                    "drone": {"quadcopter": 4, "heavy_lift": 4},
                    "personnel": {"medic": 10},
                    "equipment": {},
                },
            )
        }
    )
    allocs = parse_allocations(
        "base-delhi-01",
        RecommendedAssetsIn(drones=6, personnel=0, equipment=[]),
        primary_drone_subtype="quadcopter",
        primary_personnel_subtype="medic",
    )
    assert len(allocs) == 1
    assert allocs[0].unit_subtype == "quadcopter" and allocs[0].count == 6

    inc_id = uuid.uuid4()
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=6, personnel=0, equipment=[]),
    )
    s1 = FakeS1Client(
        {
            str(inc_id): IncidentIn(
                id=inc_id,
                latitude=28.6139,
                longitude=77.2090,
                incident_type="flood",
                severity="high",
            )
        }
    )
    async with factory() as session:
        mission = await process_dispatch_ready(
            dispatch,
            session,
            s1_client=s1,
            registry=reg,
            planner=MissionPlanner(),
            spillover_enabled=False,
        )
    assert mission is not None
    assert mission.status == "rejected"
    assert mission.outcome_reason == "insufficient_fleet_capacity"

    async with factory() as check_sess:
        assert await check_sess.scalar(select(func.count(DroneReservation.id))) == 0


async def test_missing_equipment_subtype_rejects_mission(db_session_factory, small_registry):
    """Config drift guard: missing equipment subtype rejects mission with no partial reserve."""
    _, factory = db_session_factory
    inc_id = uuid.uuid4()
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(
            drones=2,
            personnel=2,
            equipment=["water_pump", "boat", "medical_kit"],
        ),
    )
    s1 = FakeS1Client(
        {
            str(inc_id): IncidentIn(
                id=inc_id,
                latitude=28.6139,
                longitude=77.2090,
                incident_type="flood",
                severity="high",
            )
        }
    )
    async with factory() as session:
        mission = await process_dispatch_ready(
            dispatch,
            session,
            s1_client=s1,
            registry=small_registry,
            planner=MissionPlanner(),
        )
    assert mission is not None
    assert mission.status == "rejected"
    assert mission.outcome_reason == "insufficient_fleet_capacity"
    async with factory() as check_sess:
        assert await check_sess.scalar(select(func.count(DroneReservation.id))) == 0
