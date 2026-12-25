"""Tests for S9 transactional outbox sweeper (null, retry, DLQ, flat payload)."""

import uuid
from pathlib import Path

from sqlalchemy import func, select

from app.metrics import DLQ_DEPTH_GAUGE
from app.models import TriageDlq, TriageOutbox
from app.outbox import sweep_outbox_once
from app.publishers.composite import CompositePublisher
from app.publishers.null import NullPublisher
from app.service import process_incident
from app.triage.engine import TriageEngine
from app.triage.rules import load_triage_rules
from tests.conftest import FakeKafkaPublisher, FakeNatsPublisher


async def _noop_sleep(_seconds: float) -> None:
    return None


async def _seed_one_outbox(factory, rules_path: Path) -> str:
    engine = TriageEngine(load_triage_rules(rules_path))
    inc_id = str(uuid.uuid4())
    async with factory() as session:
        await process_incident(
            {
                "id": inc_id,
                "source": "manual",
                "incident_type": "flood",
                "severity": "low",
                "is_recent": False,
                "metadata_json": {},
            },
            session,
            engine,
            bus="kafka",
        )
    return inc_id


async def test_outbox_null_mode_publishes_in_one_cycle(db_session_factory, rules_path: Path):
    _, factory = db_session_factory
    await _seed_one_outbox(factory, rules_path)
    stats = await sweep_outbox_once(
        factory,
        CompositePublisher([NullPublisher()]),
        sleep_fn=_noop_sleep,
    )
    assert stats["published"] == 1
    async with factory() as session:
        row = await session.scalar(select(TriageOutbox))
    assert row is not None and row.published_at is not None


async def test_outbox_both_mode_kafka_fails_twice_then_succeeds(
    db_session_factory, rules_path: Path
):
    _, factory = db_session_factory
    inc_id = await _seed_one_outbox(factory, rules_path)
    fake_nats = FakeNatsPublisher()
    fake_kafka = FakeKafkaPublisher(fail_times=2)
    pub = CompositePublisher([fake_nats, fake_kafka])

    stats = await sweep_outbox_once(
        factory,
        pub,
        backoff_seconds=[0.0, 0.0, 0.0],
        sleep_fn=_noop_sleep,
    )
    assert stats["published"] == 1
    assert fake_kafka.calls == 3
    assert len(fake_kafka.events) == 1
    # Flat TriageResult JSON with no wrapper
    assert "event" not in fake_kafka.events[0]
    assert fake_kafka.events[0]["incident_id"] == inc_id

    async with factory() as session:
        row = await session.scalar(select(TriageOutbox))
    assert row is not None
    assert row.attempts == 3
    assert row.published_at is not None


async def test_outbox_moves_to_dlq_after_10_attempts(db_session_factory, rules_path: Path):
    _, factory = db_session_factory
    await _seed_one_outbox(factory, rules_path)
    fake_nats = FakeNatsPublisher()
    fake_kafka = FakeKafkaPublisher(fail_times=999)
    pub = CompositePublisher([fake_nats, fake_kafka])

    for _ in range(5):
        await sweep_outbox_once(
            factory,
            pub,
            max_attempts=10,
            backoff_seconds=[0.0, 0.0, 0.0],
            sleep_fn=_noop_sleep,
        )

    async with factory() as session:
        outbox_count = await session.scalar(select(func.count(TriageOutbox.id)))
        dlq_count = await session.scalar(select(func.count(TriageDlq.id)))
        dlq_row = await session.scalar(select(TriageDlq))

    assert outbox_count == 0
    assert dlq_count == 1
    assert dlq_row is not None and dlq_row.attempts == 10
    assert DLQ_DEPTH_GAUGE._value.get() == 1
