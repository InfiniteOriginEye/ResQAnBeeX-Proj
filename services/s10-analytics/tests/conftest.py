"""Shared pytest fixtures for S10 Analytics tests."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.aggregation.refresher import reset_refresh_state
from app.clients.s3_client import FetchFailed
from app.config import Settings
from app.db import Base, create_engine_and_sessionmaker
from app.main import create_app
from app.schemas import S3BaseConfig, S3BasesConfig, S3FleetState, S3FleetStateBase

TEST_API_KEY = "test-s10-api-key"


class FakeConsumer:
    """In-memory CompositeConsumer stand-in with controllable per-bus status."""

    def __init__(self, statuses: dict[str, str] | None = None) -> None:
        self._statuses = statuses or {"kafka": "running", "nats": "disabled"}
        self.started = False
        self.stopped = False

    def statuses(self) -> dict[str, str]:
        return dict(self._statuses)

    def set_status(self, bus: str, state: str) -> None:
        self._statuses[bus] = state

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def run(self, _on_event: Any) -> None:
        return None


class FakeS3Client:
    """Configurable S3Client stand-in for API and health tests."""

    def __init__(
        self,
        *,
        config: S3BasesConfig | None = None,
        fleet_state: S3FleetState | None = None,
        healthy: bool = True,
        raise_on_fetch: bool = False,
    ) -> None:
        self.config = config or S3BasesConfig(
            bases=[
                S3BaseConfig(
                    base_id="base-delhi-01",
                    base_name="Delhi Base",
                    latitude=28.6139,
                    longitude=77.2090,
                    fleet={
                        "drone": {"quadcopter": 10, "heavy_lift": 4},
                        "personnel": {"medic": 20},
                    },
                ),
                S3BaseConfig(
                    base_id="base-mumbai-01",
                    base_name="Mumbai Base",
                    latitude=19.0760,
                    longitude=72.8777,
                    fleet={
                        "drone": {"quadcopter": 8, "heavy_lift": 2},
                        "personnel": {"medic": 10},
                    },
                ),
            ]
        )
        self.fleet_state = fleet_state or S3FleetState(
            snapshot_at=datetime.now(UTC),
            bases=[
                S3FleetStateBase(
                    base_id="base-delhi-01",
                    reserved_by_subtype={"drone:quadcopter": 5, "personnel:medic": 4},
                ),
                S3FleetStateBase(
                    base_id="base-mumbai-01",
                    reserved_by_subtype={"drone:quadcopter": 2},
                ),
            ],
        )
        self.healthy = healthy
        self.raise_on_fetch = raise_on_fetch

    async def fetch_config(self) -> S3BasesConfig:
        if self.raise_on_fetch:
            raise FetchFailed("S3 unreachable")
        return self.config

    async def fetch_fleet_state(self) -> S3FleetState:
        if self.raise_on_fetch:
            raise FetchFailed("S3 unreachable")
        return self.fleet_state

    async def probe_health(self, timeout_seconds: float = 2.0) -> bool:
        return self.healthy


@dataclass
class ApiBundle:
    client: httpx.AsyncClient
    session_factory: async_sessionmaker[AsyncSession]
    engine: AsyncEngine
    consumer: FakeConsumer
    s3_client: FakeS3Client
    settings: Settings


@pytest.fixture
async def db_session_factory(
    tmp_path: Path,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    db_path = tmp_path / "test_s10.db"
    engine, sf = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield sf
    finally:
        await engine.dispose()


@pytest.fixture
async def api_bundle(tmp_path: Path) -> AsyncGenerator[ApiBundle, None]:
    reset_refresh_state()
    db_path = tmp_path / "api_s10.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    settings = Settings(
        S10_ENV="dev",
        S10_DATABASE_URL=db_url,
        S10_API_KEY=TEST_API_KEY,
        S10_EVENT_BUS_MODE="kafka",
        S10_ROLLUP_REFRESH_ENABLED=True,
        S10_HEALTH_DEGRADED_REFRESH_AGE=600,
    )
    consumer = FakeConsumer()
    s3_client = FakeS3Client()
    app = create_app(
        settings_override=settings,
        consumer_override=consumer,  # type: ignore[arg-type]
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
                s3_client=s3_client,
                settings=settings,
            )
    reset_refresh_state()


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = TEST_API_KEY) -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make
