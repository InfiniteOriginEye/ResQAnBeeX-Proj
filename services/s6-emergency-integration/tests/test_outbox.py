"""Tests for S6 outbox sweeper (null, retry, DLQ, flat payload, Kafka partition key)."""

import uuid
from unittest.mock import AsyncMock

from sqlalchemy import func, select

from app.metrics import DLQ_DEPTH_GAUGE
from app.models import IntegrationDlq, IntegrationOutbox
from app.outbox import sweep_outbox_once
from app.publishers.composite import CompositePublisher
from app.publishers.kafka import KafkaPublisher
from app.publishers.null import NullPublisher
from app.schemas import IncidentIn, ResourceRequirementsIn, TriageIn
from app.service import process_triage
from app.sources.memory import MemoryHazardSource, MemoryResourceSource
from tests.conftest import FakeKafkaPublisher, FakeNatsPublisher, FakeS1Client


async def _noop_sleep(_s: float) -> None:
    return None


async def _seed_dispatch(factory) -> tuple[str, str]:
    inc_id = uuid.uuid4()
    tri_id = uuid.uuid4()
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
        id=tri_id,
        incident_id=inc_id,
        triage_level="HIGH",
        resource_requirements=ResourceRequirementsIn(drones=2, personnel=4, equipment=[]),
    )
    async with factory() as session:
        await process_triage(
            tri,
            session,
            s1_client=s1,
            resource_source=MemoryResourceSource(),
            hazard_source=MemoryHazardSource(),
            bus="kafka",
        )
    return str(inc_id), str(tri_id)


async def test_outbox_null_mode_marks_published(seeded_factory):
    await _seed_dispatch(seeded_factory)
    stats = await sweep_outbox_once(
        seeded_factory,
        CompositePublisher([NullPublisher()]),
        sleep_fn=_noop_sleep,
    )
    assert stats["published"] == 1
    async with seeded_factory() as session:
        row = await session.scalar(select(IntegrationOutbox))
    assert row is not None and row.published_at is not None


async def test_outbox_both_mode_retry_and_flat_payload(seeded_factory):
    inc_id, _ = await _seed_dispatch(seeded_factory)
    fake_nats = FakeNatsPublisher()
    fake_kafka = FakeKafkaPublisher(fail_times=2)
    pub = CompositePublisher([fake_nats, fake_kafka])

    stats = await sweep_outbox_once(
        seeded_factory,
        pub,
        backoff_seconds=[0.0, 0.0, 0.0],
        sleep_fn=_noop_sleep,
    )
    assert stats["published"] == 1
    assert len(fake_kafka.events) == 1
    topic, payload = fake_kafka.events[0]
    assert topic == "dispatch.ready"
    assert "event" not in payload and "data" not in payload
    assert payload["incident_id"] == inc_id


async def test_outbox_moves_to_dlq_after_10_attempts(seeded_factory):
    await _seed_dispatch(seeded_factory)
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher(fail_times=999)])

    for _ in range(5):
        await sweep_outbox_once(
            seeded_factory,
            pub,
            max_attempts=10,
            backoff_seconds=[0.0, 0.0, 0.0],
            sleep_fn=_noop_sleep,
        )

    async with seeded_factory() as session:
        assert await session.scalar(select(func.count(IntegrationOutbox.id))) == 0
        dlq_row = await session.scalar(select(IntegrationDlq))
    assert dlq_row is not None and dlq_row.attempts == 10
    assert DLQ_DEPTH_GAUGE._value.get() == 1


async def test_kafka_publisher_keys_by_incident_id():
    pub = KafkaPublisher("unused:9092", topic="dispatch.ready")
    mock_producer = AsyncMock()
    pub._producer = mock_producer
    inc_id = str(uuid.uuid4())
    await pub.publish({"id": str(uuid.uuid4()), "incident_id": inc_id, "decision": "ready"})
    mock_producer.send_and_wait.assert_awaited_once()
    assert mock_producer.send_and_wait.call_args.kwargs["key"] == inc_id
