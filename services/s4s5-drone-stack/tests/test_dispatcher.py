"""Tests for S5 dispatcher consuming S3 mission.started events."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.command.dispatcher import handle_mission_started
from app.metrics import DISPATCH_ORDERS_CREATED_TOTAL
from app.models import DispatchOrder, Drone, MissionProgress
from tests.conftest import FakePublisher


def _mission_started_event(mission_id: uuid.UUID, assignments: list[dict]) -> dict:
    return {
        "id": str(mission_id),
        "dispatch_decision_id": str(uuid.uuid4()),
        "incident_id": str(uuid.uuid4()),
        "triage_result_id": str(uuid.uuid4()),
        "status": "in_progress",
        "in_progress_at": datetime.now(UTC).isoformat(),
        "nearest_base": "base-delhi-01",
        "waypoints": [
            {
                "sequence": 1,
                "latitude": 28.6139,
                "longitude": 77.209,
                "label": "base",
                "eta_seconds": 0,
            },
            {
                "sequence": 2,
                "latitude": 28.62,
                "longitude": 77.22,
                "label": "incident",
                "eta_seconds": 120,
            },
        ],
        "assignments": assignments,
        "estimated_arrival_seconds": 120,
    }


async def test_mission_started_filters_drones_marks_busy_and_publishes_progress(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    pub = FakePublisher()
    mission_id = uuid.uuid4()
    event = _mission_started_event(
        mission_id,
        [
            {
                "unit_id": "base-delhi-01:drone:quadcopter:0001",
                "unit_type": "drone",
                "unit_subtype": "quadcopter",
            },
            {
                "unit_id": "base-delhi-01:drone:heavy_lift:0001",
                "unit_type": "drone",
                "unit_subtype": "heavy_lift",
            },
            {
                "unit_id": "base-delhi-01:personnel:medic:0001",
                "unit_type": "personnel",
                "unit_subtype": "medic",
            },
            {
                "unit_id": "base-delhi-01:equipment:boat:0001",
                "unit_type": "equipment",
                "unit_subtype": "boat",
            },
        ],
    )
    before = DISPATCH_ORDERS_CREATED_TOTAL._value.get()

    async with db_session_factory() as session:
        order, created = await handle_mission_started(event, session, publisher=pub)

    assert created is True
    assert DISPATCH_ORDERS_CREATED_TOTAL._value.get() == before + 1
    assert order.drone_ids == [
        "base-delhi-01:drone:quadcopter:0001",
        "base-delhi-01:drone:heavy_lift:0001",
    ]

    async with db_session_factory() as session:
        d1 = await session.get(Drone, "base-delhi-01:drone:quadcopter:0001")
        prog = await session.get(MissionProgress, mission_id)
    assert d1 is not None and d1.status == "busy"
    assert prog is not None
    assert prog.drones_expected == 2
    assert prog.drones_arrived == 0
    assert prog.pct_complete == 0.0

    assert len(pub.events) == 1
    topic, payload = pub.events[0]
    assert topic == "mission.progress"
    assert "event" not in payload and "data" not in payload
    assert payload["pct_complete"] == 0.0


async def test_duplicate_mission_started_is_idempotent(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    pub = FakePublisher()
    mission_id = uuid.uuid4()
    event = _mission_started_event(
        mission_id,
        [{"unit_id": "base-delhi-01:drone:quadcopter:0001", "unit_type": "drone"}],
    )

    async with db_session_factory() as session:
        o1, c1 = await handle_mission_started(event, session, publisher=pub)
    async with db_session_factory() as session:
        o2, c2 = await handle_mission_started(event, session, publisher=pub)

    assert c1 is True
    assert c2 is False
    assert o1.id == o2.id
    async with db_session_factory() as session:
        cnt = await session.scalar(select(func.count(DispatchOrder.id)))
    assert cnt == 1


async def test_mission_started_with_zero_drones_sets_expected_zero(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mission_id = uuid.uuid4()
    event = _mission_started_event(
        mission_id,
        [{"unit_id": "base-delhi-01:personnel:medic:0001", "unit_type": "personnel"}],
    )
    async with db_session_factory() as session:
        order, created = await handle_mission_started(event, session)
        prog = await session.get(MissionProgress, mission_id)

    assert created is True
    assert order.drone_ids == []
    assert prog is not None
    assert prog.drones_expected == 0
    assert prog.pct_complete == 100.0
