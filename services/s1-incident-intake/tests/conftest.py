"""Shared pytest fixtures for S1 Phase 1 & Phase 2 tests."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.publishers.composite import CompositePublisher
from app.rate_limit import limiter

TEST_API_KEY = "test-s1-api-key"
TEST_WEBHOOK_SECRET = "test-erss-secret"


class FakeNatsPublisher:
    """In-memory fake NATS publisher supporting controlled failure injection."""

    name: str = "nats"

    def __init__(
        self,
        topic: str = "incident.created",
        fail_times: int = 0,
        healthy: bool = True,
    ) -> None:
        self.topic = topic
        self.fail_times = fail_times
        self.healthy = healthy
        self.attempts = 0
        self.events: list[dict[str, Any]] = []

    def is_healthy(self) -> bool:
        return self.healthy

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any]) -> None:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise RuntimeError(f"Simulated NATS outage (attempt {self.attempts})")
        self.events.append(event)


class FakeKafkaPublisher:
    """In-memory fake Kafka publisher supporting failing on first N attempts."""

    name: str = "kafka"

    def __init__(
        self,
        topic: str = "incidents.created",
        fail_times: int = 0,
        healthy: bool = True,
    ) -> None:
        self.topic = topic
        self.fail_times = fail_times
        self.healthy = healthy
        self.attempts = 0
        self.events: list[dict[str, Any]] = []

    def is_healthy(self) -> bool:
        return self.healthy

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any]) -> None:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise RuntimeError(f"Simulated Kafka outage (attempt {self.attempts})")
        self.events.append(event)


@pytest.fixture
def rules_path() -> Path:
    return Path(__file__).resolve().parent.parent / "config" / "enrichment_rules.yaml"


@pytest.fixture
def fake_nats() -> FakeNatsPublisher:
    return FakeNatsPublisher()


@pytest.fixture
def fake_kafka() -> FakeKafkaPublisher:
    return FakeKafkaPublisher()


@pytest.fixture
def composite_publisher(
    fake_nats: FakeNatsPublisher, fake_kafka: FakeKafkaPublisher
) -> CompositePublisher:
    return CompositePublisher([fake_nats, fake_kafka])


@pytest.fixture
async def s1_app_bundle(
    tmp_path: Path, rules_path: Path, composite_publisher: CompositePublisher
) -> AsyncIterator[dict[str, Any]]:
    db_file = tmp_path / "test_s1.db"
    settings = Settings(
        S1_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S1_API_KEY=TEST_API_KEY,
        S1_ERSS_WEBHOOK_SECRET=TEST_WEBHOOK_SECRET,
        S1_ENRICHMENT_RULES_PATH=str(rules_path),
        S1_RATE_LIMIT_INGEST="200/minute",
        S1_MAX_REQUEST_BODY_BYTES=262_144,
        S1_OUTBOX_ENABLED=False,
        EVENT_BUS_MODE="both",
    )
    limiter.reset()
    app = create_app(
        settings_override=settings,
        publisher_override=composite_publisher,
        start_sweeper=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield {
                "app": app,
                "client": client,
                "publisher": composite_publisher,
                "session_factory": app.state.session_factory,
                "settings": settings,
            }


@pytest.fixture
async def client_and_publisher(
    s1_app_bundle: dict[str, Any],
) -> AsyncIterator[tuple[AsyncClient, CompositePublisher]]:
    yield s1_app_bundle["client"], s1_app_bundle["publisher"]


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = TEST_API_KEY) -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make
