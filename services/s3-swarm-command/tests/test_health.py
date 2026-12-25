"""Tests for S3 /health degradation conditions, S1 probe, and fleet counts."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base
from app.main import create_app
from app.models import SwarmDlq, SwarmOutbox
from app.publishers.composite import CompositePublisher
from tests.conftest import FakeConsumer, FakeKafkaPublisher, FakeNatsPublisher, FakeS1Client


def _make_app(tmp_path: Path, bases_yaml: Path, *, s1_healthy: bool = True):
    db_file = tmp_path / "test_s3_health.db"
    settings = Settings(
        S3_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S3_BASES_YAML_PATH=str(bases_yaml),
        S3_EVENT_BUS_MODE="both",
        S3_OUTBOX_ENABLED=False,
    )
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    cons = CompositeConsumer([FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")])
    return create_app(
        settings_override=settings,
        publisher_override=pub,
        consumer_override=cons,
        s1_client_override=FakeS1Client(healthy=s1_healthy),
        start_background_tasks=False,
    )


async def test_health_ok_with_fleet_counts(tmp_path: Path, bases_yaml: Path):
    app = _make_app(tmp_path, bases_yaml, s1_healthy=True)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["bases_loaded"] == 7
    assert body["fleet_units_total"] == 1300
    assert body["active_reservations"] == {"drone": 0, "personnel": 0, "equipment": 0}
    assert body["missions_by_status"] == {
        "assigned": 0,
        "in_progress": 0,
        "completed": 0,
        "aborted": 0,
        "rejected": 0,
    }
    assert body["missions_in_flight"] == 0


async def test_health_degraded_on_outbox_dlq_and_s1_down(tmp_path: Path, bases_yaml: Path):
    app = _make_app(tmp_path, bases_yaml, s1_healthy=False)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        now = datetime.now(UTC)
        async with app.state.session_factory() as session:
            session.add(
                SwarmOutbox(
                    id=uuid.uuid4(),
                    mission_id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    topic="mission.assigned",
                    payload={"id": str(uuid.uuid4())},
                    attempts=1,
                    created_at=now - timedelta(seconds=120),
                )
            )
            session.add(
                SwarmDlq(
                    id=uuid.uuid4(),
                    mission_id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    topic="mission.assigned",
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
    assert body["s1_reachable"] == "fail"
    assert body["outbox"]["pending"] == 1
    assert body["dlq"]["recent"] == 1
