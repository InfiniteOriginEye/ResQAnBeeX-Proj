"""Tests for gating S6 triage consumer behind successful bootstrap (Phase 11)."""

import asyncio
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.clients.s1_client import FetchFailed
from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.consumers.fleet_state_consumer import CompositeFleetStateConsumer
from app.db import Base, create_engine_and_sessionmaker
from app.main import create_app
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


async def _poll_until(client: AsyncClient, predicate, timeout: float = 5.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    last_body = None
    while loop.time() < deadline:
        resp = await client.get("/health")
        assert resp.status_code == 200
        last_body = resp.json()
        if predicate(last_body):
            return last_body
        await asyncio.sleep(0.05)
    raise AssertionError(f"Timed out waiting for health condition; last={last_body}")


async def test_triage_consumer_gated_while_s3_unreachable(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
):
    db_file = tmp_path / "gate_unreachable.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine, _ = create_engine_and_sessionmaker(db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    settings = Settings(
        S6_DATABASE_URL=db_url,
        S6_RESOURCES_YAML_PATH=str(resources_yaml),
        S6_HAZARDS_YAML_PATH=str(hazards_yaml),
        S6_EVENT_BUS_MODE="both",
        S6_OUTBOX_ENABLED=False,
        S6_FLEET_SYNC_ENABLED=True,
        S6_FLEET_SYNC_INTERVAL_SECONDS=300,
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer(
            [FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")]
        ),
        fleet_state_consumer_override=CompositeFleetStateConsumer(
            [
                FakeFleetStateConsumer("fleet_state_kafka", "running"),
                FakeFleetStateConsumer("fleet_state_nats", "running"),
            ]
        ),
        s1_client_override=FakeS1Client(healthy=True),
        s3_client_override=FakeS3Client(raise_exc=FetchFailed("s3 down")),
        start_background_tasks=True,
        seed_on_startup=False,
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            body = await _poll_until(ac, lambda b: b["bootstrap"]["last_error"] is not None)
    assert body["bootstrap"]["enabled"] is True
    assert body["bootstrap"]["completed"] is False
    assert body["bootstrap"]["triage_consumer_gated"] is True
    assert body["consumers"]["triage_kafka"] == "gated"
    assert body["consumers"]["triage_nats"] == "gated"
    assert body["consumers"]["fleet_state_kafka"] == "running"
    assert body["consumers"]["fleet_state_nats"] == "running"
    assert body["status"] == "degraded"


async def test_triage_consumer_ungates_after_bootstrap_succeeds(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
):
    db_file = tmp_path / "gate_ok.db"
    settings = Settings(
        S6_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S6_RESOURCES_YAML_PATH=str(resources_yaml),
        S6_HAZARDS_YAML_PATH=str(hazards_yaml),
        S6_EVENT_BUS_MODE="both",
        S6_OUTBOX_ENABLED=False,
        S6_FLEET_SYNC_ENABLED=True,
        S6_FLEET_SYNC_INTERVAL_SECONDS=300,
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer(
            [FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")]
        ),
        fleet_state_consumer_override=CompositeFleetStateConsumer(
            [
                FakeFleetStateConsumer("fleet_state_kafka", "running"),
                FakeFleetStateConsumer("fleet_state_nats", "running"),
            ]
        ),
        s1_client_override=FakeS1Client(healthy=True),
        s3_client_override=FakeS3Client(),
        start_background_tasks=True,
        seed_on_startup=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            await seed_from_yaml(session, resources_yaml, hazards_yaml)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            body = await _poll_until(ac, lambda b: b["bootstrap"]["completed"] is True)
    assert body["bootstrap"]["triage_consumer_gated"] is False
    assert body["consumers"]["triage_kafka"] == "running"
    assert body["consumers"]["triage_nats"] == "running"
    assert body["status"] == "ok"


async def test_fleet_sync_disabled_starts_triage_immediately(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
):
    db_file = tmp_path / "gate_disabled.db"
    settings = Settings(
        S6_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S6_RESOURCES_YAML_PATH=str(resources_yaml),
        S6_HAZARDS_YAML_PATH=str(hazards_yaml),
        S6_EVENT_BUS_MODE="both",
        S6_OUTBOX_ENABLED=False,
        S6_FLEET_SYNC_ENABLED=False,
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer(
            [FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")]
        ),
        fleet_state_consumer_override=CompositeFleetStateConsumer(
            [
                FakeFleetStateConsumer("fleet_state_kafka", "running"),
                FakeFleetStateConsumer("fleet_state_nats", "running"),
            ]
        ),
        s1_client_override=FakeS1Client(healthy=True),
        s3_client_override=FakeS3Client(raise_exc=FetchFailed("should not be called")),
        start_background_tasks=False,
        seed_on_startup=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["bootstrap"]["enabled"] is False
    assert body["bootstrap"]["triage_consumer_gated"] is False
    assert body["consumers"]["triage_kafka"] == "running"
    assert body["consumers"]["fleet_state_kafka"] == "running"
    assert body["status"] == "ok"
