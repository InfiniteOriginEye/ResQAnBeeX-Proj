"""Tests for S3 outbox sweeper (routing, flat payload, retry, DLQ, Kafka key)."""

import uuid
from unittest.mock import AsyncMock

from sqlalchemy import func, select

from app.models import SwarmDlq, SwarmOutbox
from app.outbox import sweep_outbox_once
from app.planner.planner import MissionPlanner
from app.publishers.composite import CompositePublisher
from app.publishers.kafka import KafkaPublisher
from app.publishers.null import NullPublisher
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeKafkaPublisher, FakeNatsPublisher, FakeS1Client


async def _noop_sleep(_s: float) -> None:
    return None


async def _seed_mission(factory, registry, drones: int = 2) -> str:
    inc_id = uuid.uuid4()
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=drones, personnel=0, equipment=[]),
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
        await process_dispatch_ready(
            dispatch, session, s1_client=s1, registry=registry, planner=MissionPlanner()
        )
    return str(inc_id)


async def test_outbox_null_and_both_mode_retry_and_routing(db_session_factory, small_registry):
    _, factory = db_session_factory
    assigned_inc = await _seed_mission(factory, small_registry, drones=2)
    rejected_inc = await _seed_mission(factory, small_registry, drones=20)

    fake_nats = FakeNatsPublisher()
    fake_kafka = FakeKafkaPublisher(fail_times=2)
    pub = CompositePublisher([fake_nats, fake_kafka])
    stats = await sweep_outbox_once(
        factory, pub, backoff_seconds=[0.0, 0.0, 0.0], sleep_fn=_noop_sleep
    )
    assert stats["published"] == 3
    by_topic = {topic: payload for topic, payload in fake_kafka.events}
    assert set(by_topic.keys()) == {"mission.assigned", "mission.rejected", "fleet.state"}
    assert by_topic["mission.assigned"]["incident_id"] == assigned_inc
    assert by_topic["mission.rejected"]["incident_id"] == rejected_inc
    assert "event" not in by_topic["mission.assigned"]
    assert "data" not in by_topic["mission.assigned"]
    assert "event" not in by_topic["fleet.state"]
    assert "data" not in by_topic["fleet.state"]
    keys_by_topic = dict(fake_kafka.partition_keys)
    assert keys_by_topic["mission.assigned"] == assigned_inc
    assert keys_by_topic["mission.rejected"] == rejected_inc
    assert keys_by_topic["fleet.state"] == "base-delhi-01"


async def test_outbox_null_mode_and_dlq_after_10_attempts(db_session_factory, small_registry):
    _, factory = db_session_factory
    await _seed_mission(factory, small_registry, drones=1)
    assert (
        await sweep_outbox_once(
            factory, CompositePublisher([NullPublisher()]), sleep_fn=_noop_sleep
        )
    )["published"] == 2

    await _seed_mission(factory, small_registry, drones=1)
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher(fail_times=999)])
    for _ in range(5):
        await sweep_outbox_once(
            factory, pub, max_attempts=10, backoff_seconds=[0.0, 0.0, 0.0], sleep_fn=_noop_sleep
        )
    async with factory() as session:
        assert (
            await session.scalar(
                select(func.count(SwarmOutbox.id)).where(SwarmOutbox.published_at.is_(None))
            )
            == 0
        )
        dlq_row = await session.scalar(select(SwarmDlq))
    assert dlq_row is not None and dlq_row.attempts == 10


async def test_kafka_publisher_keys_by_incident_id():
    pub = KafkaPublisher("unused:9092", topic="mission.assigned")
    mock_producer = AsyncMock()
    pub._producer = mock_producer
    inc_id = str(uuid.uuid4())
    await pub.publish({"id": str(uuid.uuid4()), "incident_id": inc_id})
    assert mock_producer.send_and_wait.call_args.kwargs["key"] == inc_id
