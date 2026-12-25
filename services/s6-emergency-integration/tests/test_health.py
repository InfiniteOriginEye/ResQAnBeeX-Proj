"""Tests for S6 /health degradation conditions, S1 probe, and seed counts."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.consumers.fleet_state_consumer import CompositeFleetStateConsumer
from app.db import Base
from app.main import create_app
from app.models import IntegrationDlq, IntegrationOutbox
from app.publishers.composite import CompositePublisher
from app.sources.seed import seed_from_yaml
from tests.conftest import (
    FakeConsumer,
    FakeFleetStateConsumer,
    FakeKafkaPublisher,
    FakeNatsPublisher,
    FakeS1Client,
    FakeS3Client,
)


def _make_app(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
    *,
    s1_healthy: bool = True,
    fleet_state_state: str = "running",
):
    db_file = tmp_path / "test_s6_health.db"
    settings = Settings(
        S6_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S6_RESOURCES_YAML_PATH=str(resources_yaml),
        S6_HAZARDS_YAML_PATH=str(hazards_yaml),
        S6_EVENT_BUS_MODE="both",
        S6_OUTBOX_ENABLED=False,
        S6_FLEET_SYNC_ENABLED=False,
    )
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    cons = CompositeConsumer([FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")])
    fs_cons = CompositeFleetStateConsumer(
        [
            FakeFleetStateConsumer("fleet_state_kafka", fleet_state_state),
            FakeFleetStateConsumer("fleet_state_nats", "running"),
        ]
    )
    return create_app(
        settings_override=settings,
        publisher_override=pub,
        consumer_override=cons,
        fleet_state_consumer_override=fs_cons,
        s1_client_override=FakeS1Client(healthy=s1_healthy),
        s3_client_override=FakeS3Client(),
        start_background_tasks=False,
        seed_on_startup=False,
    )


async def test_health_ok_with_seed_counts(tmp_path: Path, resources_yaml: Path, hazards_yaml: Path):
    app = _make_app(tmp_path, resources_yaml, hazards_yaml, s1_healthy=True)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            await seed_from_yaml(session, resources_yaml, hazards_yaml)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["s1_reachable"] == "ok"
    assert body["resources_seeded"] == 175
    assert body["hazards_seeded"] == 8
    assert body["consumers"]["fleet_state_kafka"] == "running"
    assert body["consumers"]["fleet_state_nats"] == "running"


async def test_health_degraded_when_fleet_state_consumer_stopped(
    tmp_path: Path, resources_yaml: Path, hazards_yaml: Path
):
    app = _make_app(tmp_path, resources_yaml, hazards_yaml, fleet_state_state="stopped")
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["consumers"]["fleet_state_kafka"] == "stopped"


async def test_health_degraded_on_stale_outbox_and_dlq_and_s1_down(
    tmp_path: Path, resources_yaml: Path, hazards_yaml: Path
):
    app = _make_app(tmp_path, resources_yaml, hazards_yaml, s1_healthy=False)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        now = datetime.now(UTC)
        async with app.state.session_factory() as session:
            session.add(
                IntegrationOutbox(
                    id=uuid.uuid4(),
                    dispatch_decision_id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    topic="dispatch.ready",
                    payload={"id": str(uuid.uuid4())},
                    attempts=1,
                    created_at=now - timedelta(seconds=120),
                )
            )
            session.add(
                IntegrationDlq(
                    id=uuid.uuid4(),
                    dispatch_decision_id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    topic="dispatch.ready",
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
