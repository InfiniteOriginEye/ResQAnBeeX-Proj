"""Shared fixtures, fake buses, and isolated SQLite async DB for S9 tests."""

import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import SERVICE_ROOT, Settings
from app.db import Base, create_engine_and_sessionmaker
from app.main import create_app
from app.publishers.composite import CompositePublisher


class FakeNatsPublisher:
    name = "nats"
    topic = "triage.completed"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[dict[str, Any]] = []
        self.fail_times = fail_times
        self.calls = 0

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any]) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"FakeNats failure #{self.calls}")
        self.events.append(event)


class FakeKafkaPublisher:
    name = "kafka"
    topic = "triage.completed"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[dict[str, Any]] = []
        self.fail_times = fail_times
        self.calls = 0

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any]) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"FakeKafka failure #{self.calls}")
        self.events.append(event)


class FakeConsumer:
    def __init__(self, name: str = "kafka", state: str = "running") -> None:
        self.name = name
        self.is_running = state == "running"
        self._state = state

    def status(self) -> str:
        return self._state

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def run(self, on_incident) -> None:
        return None


@pytest.fixture
def rules_path() -> Path:
    return SERVICE_ROOT / "config" / "triage_rules.yaml"


@pytest.fixture
def sample_incident() -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "source": "manual",
        "source_event_id": "EV-1",
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "is_recent": False,
        "metadata_json": {},
    }


@pytest.fixture
async def db_session_factory(
    tmp_path: Path,
) -> AsyncGenerator[tuple[AsyncEngine, async_sessionmaker[AsyncSession]], None]:
    db_file = tmp_path / "test_s9.db"
    engine, factory = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine, factory
    finally:
        await engine.dispose()


@pytest.fixture
async def client(tmp_path: Path, rules_path: Path) -> AsyncGenerator[AsyncClient, None]:
    db_file = tmp_path / "test_s9_api.db"
    settings = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S9_TRIAGE_RULES_PATH=str(rules_path),
        S9_EVENT_BUS_MODE="both",
        S9_OUTBOX_ENABLED=False,
    )
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    app = create_app(
        settings_override=settings,
        publisher_override=pub,
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            yield ac


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = "dev-key-change-me") -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make
