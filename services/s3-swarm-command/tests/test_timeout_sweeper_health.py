"""Health endpoint tests for S3 mission timeout sweeper observability (Phase 10)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base
from app.main import create_app
from app.publishers.composite import CompositePublisher
from app.sweeper import reset_sweeper_state, set_sweeper_state_for_test
from tests.conftest import FakeConsumer, FakeKafkaPublisher, FakeNatsPublisher, FakeS1Client


async def _make_health_client(tmp_path: Path, bases_yaml: Path, **overrides):
    db_file = tmp_path / "test_health_sweeper.db"
    defaults = {
        "S3_DATABASE_URL": f"sqlite+aiosqlite:///{db_file.as_posix()}",
        "S3_BASES_YAML_PATH": str(bases_yaml),
        "S3_EVENT_BUS_MODE": "both",
        "S3_OUTBOX_ENABLED": False,
        "S3_TIMEOUT_SWEEPER_ENABLED": True,
        "S3_TIMEOUT_SWEEPER_POLL_SECONDS": 60,
        "S3_TIMEOUT_SWEEPER_DRY_RUN": False,
    }
    defaults.update(overrides)
    settings = Settings(**defaults)
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer(
            [FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")]
        ),
        s1_client_override=FakeS1Client(healthy=True),
        start_background_tasks=False,
    )
    return app


async def test_health_sweeper_running_ok(tmp_path: Path, bases_yaml: Path):
    now = datetime.now(UTC)
    set_sweeper_state_for_test(
        last_run_started_at=now - timedelta(seconds=2),
        last_run_completed_at=now - timedelta(seconds=1),
        last_run_result="ok",
        last_aborted_count=1,
    )
    app = await _make_health_client(tmp_path, bases_yaml, S3_TIMEOUT_SWEEPER_ENABLED=True)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["timeout_sweeper"]["status"] == "running"
    assert body["timeout_sweeper"]["enabled"] is True
    assert body["timeout_sweeper"]["last_aborted_count"] == 1
    assert "uptime_seconds" in body


async def test_health_sweeper_starting_within_grace_period(tmp_path: Path, bases_yaml: Path):
    reset_sweeper_state()
    app = await _make_health_client(tmp_path, bases_yaml, S3_TIMEOUT_SWEEPER_ENABLED=True)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["timeout_sweeper"]["status"] == "starting"
    assert body["timeout_sweeper"]["last_run_completed_at"] is None


async def test_health_sweeper_stale_degrades_overall(tmp_path: Path, bases_yaml: Path):
    stale = datetime.now(UTC) - timedelta(minutes=5)
    set_sweeper_state_for_test(
        last_run_started_at=stale - timedelta(seconds=1),
        last_run_completed_at=stale,
        last_run_result="ok",
        last_aborted_count=0,
    )
    app = await _make_health_client(
        tmp_path, bases_yaml, S3_TIMEOUT_SWEEPER_ENABLED=True, S3_TIMEOUT_SWEEPER_POLL_SECONDS=60
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["timeout_sweeper"]["status"] == "stale"
    assert body["status"] == "degraded"


async def test_health_sweeper_disabled_ok(tmp_path: Path, bases_yaml: Path):
    reset_sweeper_state()
    app = await _make_health_client(tmp_path, bases_yaml, S3_TIMEOUT_SWEEPER_ENABLED=False)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["timeout_sweeper"]["status"] == "disabled"
    assert body["timeout_sweeper"]["enabled"] is False
    assert body["status"] == "ok"


async def test_health_sweeper_dry_run_flag_exposed(tmp_path: Path, bases_yaml: Path):
    now = datetime.now(UTC)
    set_sweeper_state_for_test(
        last_run_started_at=now,
        last_run_completed_at=now,
        last_run_result="ok",
        last_aborted_count=0,
    )
    app = await _make_health_client(
        tmp_path,
        bases_yaml,
        S3_TIMEOUT_SWEEPER_ENABLED=True,
        S3_TIMEOUT_SWEEPER_DRY_RUN=True,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["timeout_sweeper"]["dry_run"] is True
    assert body["timeout_sweeper"]["status"] == "running"
    assert body["status"] == "ok"
