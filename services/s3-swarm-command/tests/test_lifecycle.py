"""Critical tests for mission complete/abort lifecycle, concurrency, and fleet.state recovery."""

import asyncio
import uuid
from datetime import datetime

import pytest
from sqlalchemy import func, select

from app.lifecycle import InvalidTransition, MissionNotFound, abort_mission, complete_mission
from app.models import DroneReservation, SwarmOutbox
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeS1Client


async def _assign_one(factory, registry, drones: int = 3, personnel: int = 0):
    inc_id = uuid.uuid4()
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=drones, personnel=personnel, equipment=[]),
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
            dispatch, session, s1_client=s1, registry=registry, planner=MissionPlanner()
        )
    assert mission is not None and mission.status == "assigned"
    return mission


async def test_complete_mission_releases_units_and_emits_newer_fleet_state(
    db_session_factory, small_registry
):
    _, factory = db_session_factory
    m = await _assign_one(factory, small_registry, drones=3)

    async with factory() as session:
        done = await complete_mission(m.id, "objective_achieved", session, small_registry)
    assert done.status == "completed"
    assert done.completed_at is not None
    assert done.completion_reason == "objective_achieved"

    async with factory() as check:
        res_rows = list(
            (
                await check.scalars(
                    select(DroneReservation).where(DroneReservation.mission_id == m.id)
                )
            ).all()
        )
        assert len(res_rows) == 3
        assert all(r.status == "released" and r.released_at is not None for r in res_rows)

        outbox_rows = list(
            (await check.scalars(select(SwarmOutbox).order_by(SwarmOutbox.created_at.asc()))).all()
        )
    assert [r.topic for r in outbox_rows] == [
        "mission.assigned",
        "fleet.state",
        "mission.completed",
        "fleet.state",
    ]
    assert outbox_rows[2].partition_key == str(m.incident_id)
    assert len(outbox_rows[2].payload["released_units"]) == 3
    assert outbox_rows[3].partition_key == "base-delhi-01"
    assert outbox_rows[3].payload["reserved_by_subtype"]["drone:quadcopter"] == 0

    assign_ts = datetime.fromisoformat(outbox_rows[1].payload["assigned_at"])
    complete_ts = datetime.fromisoformat(outbox_rows[3].payload["assigned_at"])
    assert complete_ts >= assign_ts


async def test_abort_mission_and_multi_mission_partial_base_release(
    db_session_factory, small_registry
):
    _, factory = db_session_factory
    m_a = await _assign_one(factory, small_registry, drones=3)
    m_b = await _assign_one(factory, small_registry, drones=2)

    async with factory() as s1:
        await complete_mission(m_a.id, "objective_achieved", s1, small_registry)
    async with factory() as check:
        fs_rows = list(
            (
                await check.scalars(
                    select(SwarmOutbox)
                    .where(SwarmOutbox.topic == "fleet.state")
                    .order_by(SwarmOutbox.created_at.asc())
                )
            ).all()
        )
    # After completing A (3), B (2) remains reserved
    assert fs_rows[-1].payload["reserved_by_subtype"]["drone:quadcopter"] == 2

    async with factory() as s2:
        aborted = await abort_mission(m_b.id, "weather", s2, small_registry)
    assert aborted.status == "aborted" and aborted.abort_reason == "weather"
    async with factory() as check2:
        fs_last = list(
            (
                await check2.scalars(
                    select(SwarmOutbox)
                    .where(SwarmOutbox.topic == "fleet.state")
                    .order_by(SwarmOutbox.created_at.asc())
                )
            ).all()
        )[-1]
    assert fs_last.payload["reserved_by_subtype"]["drone:quadcopter"] == 0


async def test_idempotency_invalid_transitions_and_not_found(db_session_factory, small_registry):
    _, factory = db_session_factory
    m = await _assign_one(factory, small_registry, drones=2)
    async with factory() as s1:
        await complete_mission(m.id, "objective_achieved", s1, small_registry)
    async with factory() as s2:
        again = await complete_mission(m.id, "manual", s2, small_registry)
    assert again.status == "completed" and again.completion_reason == "objective_achieved"

    async with factory() as check:
        assert await check.scalar(select(func.count(SwarmOutbox.id))) == 4

    async with factory() as s3:
        with pytest.raises(InvalidTransition):
            await abort_mission(m.id, "weather", s3, small_registry)

    m2 = await _assign_one(factory, small_registry, drones=1)
    async with factory() as s4:
        await abort_mission(m2.id, "weather", s4, small_registry)
    async with factory() as s5:
        again_ab = await abort_mission(m2.id, "manual", s5, small_registry)
    assert again_ab.status == "aborted" and again_ab.abort_reason == "weather"
    async with factory() as s6:
        with pytest.raises(InvalidTransition):
            await complete_mission(m2.id, "manual", s6, small_registry)

    # Create a rejected mission explicitly
    inc_id = uuid.uuid4()
    s1_fake = FakeS1Client(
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
    async with factory() as s_rej:
        rej = await process_dispatch_ready(
            DispatchReadyIn(
                id=uuid.uuid4(),
                incident_id=inc_id,
                triage_result_id=uuid.uuid4(),
                nearest_base="base-delhi-01",
                distance_km=5.0,
                recommended_assets=RecommendedAssetsIn(drones=99, personnel=0, equipment=[]),
            ),
            s_rej,
            s1_client=s1_fake,
            registry=small_registry,
            planner=MissionPlanner(),
        )
    assert rej is not None and rej.status == "rejected"
    async with factory() as s7:
        with pytest.raises(InvalidTransition):
            await complete_mission(rej.id, "manual", s7, small_registry)
    async with factory() as s8:
        with pytest.raises(InvalidTransition):
            await abort_mission(rej.id, "manual", s8, small_registry)
    async with factory() as s9:
        with pytest.raises(MissionNotFound):
            await complete_mission(uuid.uuid4(), "manual", s9, small_registry)
    async with factory() as s10:
        with pytest.raises(MissionNotFound):
            await abort_mission(uuid.uuid4(), "manual", s10, small_registry)


async def test_concurrent_complete_and_complete_vs_abort(db_session_factory, small_registry):
    _, factory = db_session_factory
    m1 = await _assign_one(factory, small_registry, drones=2)

    async def _do_complete():
        async with factory() as session:
            return await complete_mission(m1.id, "objective_achieved", session, small_registry)

    r1, r2 = await asyncio.gather(_do_complete(), _do_complete())
    assert r1.status == "completed" and r2.status == "completed"
    async with factory() as check:
        comp_outbox = await check.scalar(
            select(func.count(SwarmOutbox.id)).where(
                SwarmOutbox.mission_id == m1.id,
                SwarmOutbox.topic.in_(["mission.completed", "fleet.state"]),
            )
        )
    # 1 assign fleet.state + 1 completed + 1 complete fleet.state = 3 rows total
    assert comp_outbox == 3

    m2 = await _assign_one(factory, small_registry, drones=2)

    async def _race_complete():
        async with factory() as session:
            try:
                await complete_mission(m2.id, "objective_achieved", session, small_registry)
                return "ok"
            except InvalidTransition:
                return "conflict"

    async def _race_abort():
        async with factory() as session:
            try:
                await abort_mission(m2.id, "weather", session, small_registry)
                return "ok"
            except InvalidTransition:
                return "conflict"

    outcomes = sorted(await asyncio.gather(_race_complete(), _race_abort()))
    assert outcomes == ["conflict", "ok"]
