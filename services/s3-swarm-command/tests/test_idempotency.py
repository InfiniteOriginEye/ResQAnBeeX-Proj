"""Tests for S3 idempotency on dispatch_decision_id including concurrent races."""

import asyncio
import uuid

from sqlalchemy import func, select

from app.models import DroneReservation, Mission, SwarmOutbox
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeS1Client


async def test_duplicate_and_concurrent_dispatch_idempotency(db_session_factory, small_registry):
    _, factory = db_session_factory
    inc_id = uuid.uuid4()
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=2, personnel=2, equipment=[]),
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

    async def _worker(bus_name: str):
        async with factory() as session:
            return await process_dispatch_ready(
                dispatch,
                session,
                s1_client=s1,
                registry=small_registry,
                planner=MissionPlanner(),
                bus=bus_name,
            )

    await asyncio.gather(_worker("kafka"), _worker("nats"))
    # Sequential redelivery
    await _worker("kafka")

    async with factory() as check:
        assert await check.scalar(select(func.count(Mission.id))) == 1
        assert await check.scalar(select(func.count(SwarmOutbox.id))) == 2
        assert await check.scalar(select(func.count(DroneReservation.id))) == 4
