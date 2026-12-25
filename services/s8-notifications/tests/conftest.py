"""Shared fixtures and fakes for S8 Notification Service tests."""

import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.consumers import CompositeConsumer
from app.db import Base, create_engine_and_sessionmaker
from app.delivery.sweeper import reset_sweeper_state
from app.main import create_app

TEST_API_KEY = "dev-key-change-me"
AUTH_HEADERS = {"X-API-Key": TEST_API_KEY}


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

    async def run(self, on_event) -> None:
        return None


def make_mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
async def db_session_factory(
    tmp_path: Path,
) -> AsyncGenerator[tuple[AsyncEngine, async_sessionmaker[AsyncSession]], None]:
    db_file = tmp_path / "test_s8.db"
    engine, factory = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine, factory
    finally:
        await engine.dispose()


@pytest.fixture
async def api_bundle(tmp_path: Path) -> AsyncGenerator[dict[str, Any], None]:
    reset_sweeper_state()
    db_file = tmp_path / "test_s8_api.db"
    settings = Settings(
        S8_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S8_API_KEY=TEST_API_KEY,
        S8_EVENT_BUS_MODE="both",
        S8_DELIVERY_ENABLED=False,
    )
    cons = CompositeConsumer([FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")])
    received: list[httpx.Request] = []

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, text="ok")

    mock_http = make_mock_client(_ok_handler)
    app = create_app(
        settings_override=settings,
        consumer_override=cons,
        http_client_override=mock_http,
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield {
                "app": app,
                "client": client,
                "sf": app.state.session_factory,
                "http": mock_http,
                "received": received,
                "settings": settings,
            }
    await mock_http.aclose()


def make_mission_payload(mission_id: uuid.UUID | None = None, **extra: Any) -> dict[str, Any]:
    mid = mission_id or uuid.uuid4()
    base = {
        "id": str(mid),
        "incident_id": str(uuid.uuid4()),
        "dispatch_decision_id": str(uuid.uuid4()),
        "triage_result_id": str(uuid.uuid4()),
        "status": "assigned",
    }
    base.update(extra)
    return base


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = TEST_API_KEY) -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make
