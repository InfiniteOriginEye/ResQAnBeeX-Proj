"""Tests for transactional outbox retry, all-or-fail partial failure, null mode, and DLQ."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.metrics import DLQ_DEPTH_GAUGE
from app.models import IncidentDlq, IncidentOutbox
from app.outbox import sweep_outbox_once
from app.publishers.composite import CompositePublisher
from app.rate_limit import limiter
from tests.conftest import TEST_API_KEY, FakeKafkaPublisher, FakeNatsPublisher

AUTH_HEADERS = {"X-API-Key": TEST_API_KEY}


def _payload(event_id: str) -> dict:
    return {
        "source": "erss_112",
        "source_event_id": event_id,
        "channel": "112",
        "incident_type": "flood",
        "severity": "low",
        "title": "Outbox test incident",
        "description": "Testing retry and all-or-fail semantics",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
    }


async def _noop_sleep(_seconds: float) -> None:
    return None


async def test_outbox_mode_null_marks_published_in_one_cycle(tmp_path: Path, rules_path: Path):
    db_file = tmp_path / "test_null.db"
    settings = Settings(
        S1_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S1_API_KEY=TEST_API_KEY,
        S1_ENRICHMENT_RULES_PATH=str(rules_path),
        S1_OUTBOX_ENABLED=False,
        EVENT_BUS_MODE="null",
    )
    limiter.reset()
    app = create_app(settings_override=settings, start_sweeper=False)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            resp = await client.post(
                "/api/v1/incidents", json=_payload("OB-NULL"), headers=AUTH_HEADERS
            )
            assert resp.status_code == 201
        stats = await sweep_outbox_once(
            app.state.session_factory,
            app.state.publisher,
            backoff_seconds=[0.0],
            sleep_fn=_noop_sleep,
        )
        assert stats["published"] == 1
        async with app.state.session_factory() as session:
            row = await session.scalar(select(IncidentOutbox))
            assert row is not None and row.published_at is not None


async def test_outbox_mode_both_kafka_fails_twice_then_succeeds(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]

    nats_pub = FakeNatsPublisher(fail_times=0)
    kafka_pub = FakeKafkaPublisher(fail_times=2)
    comp = CompositePublisher([nats_pub, kafka_pub])

    resp = await client.post("/api/v1/incidents", json=_payload("OB-RETRY"), headers=AUTH_HEADERS)
    assert resp.status_code == 201

    stats = await sweep_outbox_once(
        sf,
        comp,
        max_attempts=10,
        backoff_seconds=[0.0, 0.0, 0.0],
        sleep_fn=_noop_sleep,
    )
    assert stats["published"] == 1
    assert stats["failed"] == 0
    assert kafka_pub.attempts == 3
    # All-or-fail retries entire row across both buses
    assert nats_pub.attempts == 3

    async with sf() as session:
        row = await session.scalar(select(IncidentOutbox))
        assert row is not None
        assert row.attempts == 3
        assert row.published_at is not None


async def test_outbox_partial_failure_leaves_row_unpublished(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]

    nats_pub = FakeNatsPublisher(fail_times=0)
    kafka_pub = FakeKafkaPublisher(fail_times=100)
    comp = CompositePublisher([nats_pub, kafka_pub])

    resp = await client.post("/api/v1/incidents", json=_payload("OB-PART"), headers=AUTH_HEADERS)
    assert resp.status_code == 201

    stats = await sweep_outbox_once(
        sf,
        comp,
        max_attempts=10,
        backoff_seconds=[0.0],
        sleep_fn=_noop_sleep,
    )
    assert stats["failed"] == 1
    assert len(nats_pub.events) == 1
    assert len(kafka_pub.events) == 0

    async with sf() as session:
        row = await session.scalar(select(IncidentOutbox))
        assert row is not None
        assert row.published_at is None
        assert row.attempts == 1


async def test_outbox_moves_row_to_dlq_after_10_attempts(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]

    nats_pub = FakeNatsPublisher(fail_times=0)
    kafka_pub = FakeKafkaPublisher(fail_times=100)
    comp = CompositePublisher([nats_pub, kafka_pub])

    resp = await client.post("/api/v1/incidents", json=_payload("OB-DLQ"), headers=AUTH_HEADERS)
    assert resp.status_code == 201

    # 3 attempts per sweep x 3 sweeps = 9 attempts, 4th sweep reaches attempt 10 -> DLQ
    stats = {}
    for _ in range(4):
        stats = await sweep_outbox_once(
            sf,
            comp,
            max_attempts=10,
            backoff_seconds=[0.0, 0.0, 0.0],
            sleep_fn=_noop_sleep,
        )

    assert stats["dlq"] == 1
    assert DLQ_DEPTH_GAUGE._value.get() == 1

    async with sf() as session:
        pending = list((await session.scalars(select(IncidentOutbox))).all())
        dlq_rows = list((await session.scalars(select(IncidentDlq))).all())
        assert len(pending) == 0
        assert len(dlq_rows) == 1
        assert dlq_rows[0].attempts == 10
        assert dlq_rows[0].failed_at is not None
        assert "Simulated Kafka outage" in (dlq_rows[0].last_error or "")
