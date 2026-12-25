"""Tests for S9 /health degradation conditions and flat consumers status map."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base
from app.main import create_app
from app.models import TriageDlq, TriageOutbox
from app.publishers.composite import CompositePublisher
from tests.conftest import FakeConsumer, FakeKafkaPublisher, FakeNatsPublisher


def _make_app(tmp_path: Path, rules_path: Path):
    db_file = tmp_path / "test_health.db"
    settings = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S9_TRIAGE_RULES_PATH=str(rules_path),
        S9_EVENT_BUS_MODE="both",
        S9_OUTBOX_ENABLED=False,
    )
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    cons = CompositeConsumer([FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")])
    return create_app(
        settings_override=settings,
        publisher_override=pub,
        consumer_override=cons,
        start_background_tasks=False,
    )


async def test_health_ok_and_flat_consumers_map(tmp_path: Path, rules_path: Path):
    app = _make_app(tmp_path, rules_path)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["consumers"] == {"kafka": "running", "nats": "running"}


async def test_health_degraded_on_stale_outbox(tmp_path: Path, rules_path: Path):
    app = _make_app(tmp_path, rules_path)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            session.add(
                TriageOutbox(
                    id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    payload={"id": str(uuid.uuid4())},
                    attempts=1,
                    created_at=datetime.now(UTC) - timedelta(seconds=120),
                )
            )
            await session.commit()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["outbox"]["pending"] == 1
    assert body["outbox"]["oldest_pending_seconds"] >= 60


async def test_health_degraded_on_recent_dlq(tmp_path: Path, rules_path: Path):
    app = _make_app(tmp_path, rules_path)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            now = datetime.now(UTC)
            session.add(
                TriageDlq(
                    id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    payload={"id": str(uuid.uuid4())},
                    attempts=10,
                    last_error="kafka down",
                    created_at=now - timedelta(minutes=5),
                    failed_at=now - timedelta(seconds=60),
                )
            )
            await session.commit()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dlq"]["recent"] == 1
    assert body["dlq"]["total"] == 1
