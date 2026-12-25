"""Tests for S6 idempotency on triage_result_id including concurrent races."""

import asyncio
import uuid

from sqlalchemy import func, select

from app.metrics import TRIAGE_DUPLICATE_TOTAL
from app.models import DispatchDecision, IntegrationOutbox
from app.schemas import IncidentIn, ResourceRequirementsIn, TriageIn
from app.service import process_triage
from app.sources.memory import MemoryHazardSource, MemoryResourceSource
from tests.conftest import FakeS1Client


async def test_duplicate_triage_creates_single_decision_and_outbox(seeded_factory):
    inc_id = uuid.uuid4()
    triage_id = uuid.uuid4()
    s1 = FakeS1Client(
        {
            str(inc_id): IncidentIn(
                id=inc_id,
                incident_type="flood",
                severity="high",
                latitude=28.6139,
                longitude=77.2090,
            )
        }
    )
    tri = TriageIn(
        id=triage_id,
        incident_id=inc_id,
        triage_level="HIGH",
        resource_requirements=ResourceRequirementsIn(
            drones=2, personnel=4, equipment=["water_pump", "boat", "medical_kit"]
        ),
    )

    before_dup = TRIAGE_DUPLICATE_TOTAL.labels(bus="kafka")._value.get()
    async with seeded_factory() as s1_sess:
        d1 = await process_triage(
            tri,
            s1_sess,
            s1_client=s1,
            resource_source=MemoryResourceSource(),
            hazard_source=MemoryHazardSource(),
            bus="kafka",
        )
    async with seeded_factory() as s2_sess:
        d2 = await process_triage(
            tri,
            s2_sess,
            s1_client=s1,
            resource_source=MemoryResourceSource(),
            hazard_source=MemoryHazardSource(),
            bus="kafka",
        )

    assert d1 is not None and d2 is not None
    assert d1.id == d2.id
    assert d1.decision == "ready"
    assert TRIAGE_DUPLICATE_TOTAL.labels(bus="kafka")._value.get() == before_dup + 1

    async with seeded_factory() as s3:
        assert await s3.scalar(select(func.count(DispatchDecision.id))) == 1
        assert await s3.scalar(select(func.count(IntegrationOutbox.id))) == 1


async def test_concurrent_race_creates_exactly_one_dispatch(seeded_factory):
    inc_id = uuid.uuid4()
    triage_id = uuid.uuid4()
    s1 = FakeS1Client(
        {
            str(inc_id): IncidentIn(
                id=inc_id,
                incident_type="flood",
                severity="high",
                latitude=28.6139,
                longitude=77.2090,
            )
        }
    )
    tri = TriageIn(
        id=triage_id,
        incident_id=inc_id,
        triage_level="HIGH",
        resource_requirements=ResourceRequirementsIn(drones=2, personnel=4, equipment=[]),
    )

    async def _worker(bus_name: str):
        async with seeded_factory() as session:
            return await process_triage(
                tri,
                session,
                s1_client=s1,
                resource_source=MemoryResourceSource(),
                hazard_source=MemoryHazardSource(),
                bus=bus_name,
            )

    await asyncio.gather(_worker("kafka"), _worker("nats"))

    async with seeded_factory() as session:
        assert await session.scalar(select(func.count(DispatchDecision.id))) == 1
        assert await session.scalar(select(func.count(IntegrationOutbox.id))) == 1
