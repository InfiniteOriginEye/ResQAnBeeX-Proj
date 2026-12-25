"""Tests for idempotency and concurrent auto-complete race handling."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.command.dispatcher import create_dispatch_order, handle_mission_started
from app.command.progress import handle_drone_telemetry_event
from app.models import DispatchOrder
from tests.conftest import FakeS3Client


async def test_duplicate_mission_started_creates_single_order(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mission_id = uuid.uuid4()
    ev = {
        "id": str(mission_id),
        "nearest_base": "base-delhi-01",
        "assignments": [{"unit_id": "base-delhi-01:drone:quadcopter:0001", "unit_type": "drone"}],
    }
    async with db_session_factory() as s1:
        _, created1 = await handle_mission_started(ev, s1)
    async with db_session_factory() as s2:
        _, created2 = await handle_mission_started(ev, s2)
    assert created1 is True and created2 is False
    async with db_session_factory() as s3:
        assert await s3.scalar(select(func.count(DispatchOrder.id))) == 1


async def test_concurrent_autocomplete_409_handled_gracefully(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mission_id = uuid.uuid4()
    s3 = FakeS3Client(complete_result=False)  # simulate 409 already completed by peer
    async with db_session_factory() as session:
        await create_dispatch_order(session, mission_id=mission_id, drone_ids=["D-1"])
    async with db_session_factory() as session:
        prog = await handle_drone_telemetry_event(
            {
                "drone_id": "D-1",
                "mission_id": str(mission_id),
                "status": "arrived",
                "battery_pct": 55.0,
            },
            session,
            s3_client=s3,
            auto_complete_on_arrival=True,
        )
    assert prog is not None and prog.drones_arrived == 1
    assert s3.complete_calls == [(str(mission_id), "drones_arrived")]
