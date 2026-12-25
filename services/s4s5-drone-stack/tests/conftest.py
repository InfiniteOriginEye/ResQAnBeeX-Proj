"""Shared pytest fixtures for S4/S5 Drone Stack tests."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import Base, create_engine_and_sessionmaker
from app.main import create_app

TEST_API_KEY = "test-s45-api-key"


class FakePublisher:
    """In-memory EventPublisher capturing flat (topic, event) tuples."""

    def __init__(self, *, succeed: bool = True) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.succeed = succeed

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, topic: str, event: dict[str, Any]) -> bool:
        self.events.append((topic, dict(event)))
        return self.succeed


class FakeConsumer:
    """In-memory CompositeConsumer stand-in with controllable per-bus status."""

    def __init__(self, statuses: dict[str, str] | None = None) -> None:
        self._statuses = statuses or {"kafka": "running", "nats": "disabled"}

    def statuses(self) -> dict[str, str]:
        return dict(self._statuses)

    def set_status(self, bus: str, state: str) -> None:
        self._statuses[bus] = state

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def run(self, _on_event: Any) -> None:
        return None


class FakeS3Client:
    """Configurable S3Client stand-in tracking auto-complete calls."""

    def __init__(
        self,
        *,
        healthy: bool = True,
        complete_result: bool = True,
        known_missions: set[str] | None = None,
    ) -> None:
        self.healthy = healthy
        self.complete_result = complete_result
        self.known_missions = known_missions
        self.complete_calls: list[tuple[str, str]] = []

    async def complete_mission(self, mission_id: Any, reason: str) -> bool:
        self.complete_calls.append((str(mission_id), reason))
        return self.complete_result

    async def mission_exists(self, mission_id: Any) -> bool | None:
        if self.known_missions is None:
            return True
        return str(mission_id) in self.known_missions

    async def probe_health(self, timeout_seconds: float = 2.0) -> bool:
        return self.healthy


@dataclass
class ApiBundle:
    client: httpx.AsyncClient
    session_factory: async_sessionmaker[AsyncSession]
    engine: AsyncEngine
    consumer: FakeConsumer
    publisher: FakePublisher
    s3_client: FakeS3Client
    settings: Settings


@pytest.fixture
async def db_session_factory(
    tmp_path: Path,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    db_path = tmp_path / "test_s45.db"
    engine, sf = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield sf
    finally:
        await engine.dispose()


@pytest.fixture
async def api_bundle(tmp_path: Path) -> AsyncGenerator[ApiBundle, None]:
    db_path = tmp_path / "api_s45.db"
    settings = Settings(
        S45_ENV="dev",
        S45_DATABASE_URL=f"sqlite+aiosqlite:///{db_path}",
        S45_API_KEY=TEST_API_KEY,
        S45_EVENT_BUS_MODE="kafka",
        S45_AUTO_COMPLETE_ON_ARRIVAL=True,
        S45_AUTO_REGISTER_ON_UNKNOWN=True,
        S45_PROGRESS_THROTTLE_SECONDS=10.0,
    )
    consumer = FakeConsumer()
    publisher = FakePublisher()
    s3_client = FakeS3Client()
    app = create_app(
        settings_override=settings,
        consumer_override=consumer,  # type: ignore[arg-type]
        publisher_override=publisher,
        s3_client_override=s3_client,  # type: ignore[arg-type]
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield ApiBundle(
                client=client,
                session_factory=app.state.session_factory,
                engine=app.state.engine,
                consumer=consumer,
                publisher=publisher,
                s3_client=s3_client,
                settings=settings,
            )


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = TEST_API_KEY) -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make
