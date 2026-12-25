"""Tests for S3 process_dispatch_ready (happy path, exhausted path, multi-alloc rollback)."""

import uuid

from sqlalchemy import func, select

from app.models import DroneReservation, SwarmOutbox
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeS1Client


def _make_dispatch(inc_id: uuid.UUID, drones: int = 4, personnel: int = 0, equipment=None):
    return DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=10.0,
        recommended_assets=RecommendedAssetsIn(
            drones=drones, personnel=personnel, equipment=equipment or []
        ),
    )


def _s1_for(inc_id: uuid.UUID) -> FakeS1Client:
    return FakeS1Client(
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


async def test_happy_path_assigns_mission_and_reserves_units(db_session_factory, small_registry):
    _, factory = db_session_factory
    inc_id = uuid.uuid4()
    dispatch = _make_dispatch(inc_id, drones=2, personnel=3, equipment=["boat"])
    async with factory() as session:
        mission = await process_dispatch_ready(
            dispatch,
            session,
            s1_client=_s1_for(inc_id),
            registry=small_registry,
            planner=MissionPlanner(),
        )
    assert mission is not None and mission.status == "assigned"
    async with factory() as check:
        assert await check.scalar(select(func.count(DroneReservation.id))) == 6
        outbox_rows = list((await check.scalars(select(SwarmOutbox))).all())
    assert len(outbox_rows) == 2
    by_topic = {r.topic: r for r in outbox_rows}
    assert set(by_topic.keys()) == {"mission.assigned", "fleet.state"}
    assert by_topic["mission.assigned"].partition_key == str(inc_id)
    assert by_topic["fleet.state"].partition_key == "base-delhi-01"
    assert by_topic["fleet.state"].payload["reserved_by_subtype"]["drone:quadcopter"] == 2
    assert by_topic["fleet.state"].payload["reserved_by_subtype"]["personnel:medic"] == 3
    assert by_topic["fleet.state"].payload["reserved_by_subtype"]["equipment:boat"] == 1


async def test_exhausted_path_creates_rejected_mission_without_reservations(
    db_session_factory, small_registry
):
    _, factory = db_session_factory
    inc1 = uuid.uuid4()
    inc2 = uuid.uuid4()
    async with factory() as s1:
        await process_dispatch_ready(
            _make_dispatch(inc1, drones=6),
            s1,
            s1_client=_s1_for(inc1),
            registry=small_registry,
            planner=MissionPlanner(),
        )
    async with factory() as s2:
        m2 = await process_dispatch_ready(
            _make_dispatch(inc2, drones=4),
            s2,
            s1_client=_s1_for(inc2),
            registry=small_registry,
            planner=MissionPlanner(),
        )
    assert m2 is not None and m2.status == "rejected"
    assert m2.outcome_reason == "insufficient_fleet_capacity"
    async with factory() as check:
        assert await check.scalar(select(func.count(DroneReservation.id))) == 6
        topics = list((await check.scalars(select(SwarmOutbox.topic))).all())
    assert sorted(topics) == ["fleet.state", "mission.assigned", "mission.rejected"]


async def test_active_missions_and_released_metrics(db_session_factory, small_registry):
    from app.lifecycle import complete_mission
    from app.metrics import ACTIVE_MISSIONS_GAUGE, RESERVATION_RELEASED_TOTAL

    _, factory = db_session_factory
    inc_id = uuid.uuid4()
    before_rel = RESERVATION_RELEASED_TOTAL.labels(
        unit_type="drone", unit_subtype="quadcopter"
    )._value.get()

    async with factory() as session:
        m = await process_dispatch_ready(
            _make_dispatch(inc_id, drones=2),
            session,
            s1_client=_s1_for(inc_id),
            registry=small_registry,
            planner=MissionPlanner(),
        )
    assert m is not None
    assert ACTIVE_MISSIONS_GAUGE._value.get() == 1

    async with factory() as session2:
        await complete_mission(m.id, "objective_achieved", session2, small_registry)
    assert ACTIVE_MISSIONS_GAUGE._value.get() == 0
    assert (
        RESERVATION_RELEASED_TOTAL.labels(unit_type="drone", unit_subtype="quadcopter")._value.get()
        == before_rel + 2
    )
