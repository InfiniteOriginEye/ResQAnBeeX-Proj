"""Shared fixtures and fakes for S2 Review Dashboard tests."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.consumers import CompositeConsumer, NullConsumer
from app.db import Base, create_engine_and_sessionmaker
from app.main import create_app
from app.publishers import CompositePublisher
from app.schemas import IncidentEnrichment, TriageIn
from app.sla import reset_sla_state

TEST_API_KEY = "dev-key-change-me"


class FakePublisher:
    name = "kafka"
    topic = "incidents.approved"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[tuple[str, str | None, dict[str, Any]]] = []
        self.fail_times = fail_times
        self.calls = 0

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"simulated publish failure #{self.calls}")
        self.events.append((topic_override or self.topic, partition_key, dict(event)))


class FakeS1Client:
    def __init__(self, incidents: dict[str, IncidentEnrichment] | None = None) -> None:
        self.incidents = incidents or {}

    async def fetch_incident(self, incident_id: uuid.UUID) -> IncidentEnrichment | None:
        return self.incidents.get(str(incident_id))


class FakeS9Client:
    def __init__(self, items: list[dict[str, Any]] | None = None) -> None:
        self.items = items or []

    async def list_triage_results(self, limit: int = 200) -> list[dict[str, Any]]:
        return self.items[:limit]


def make_triage(
    *,
    incident_id: uuid.UUID | None = None,
    triage_id: uuid.UUID | None = None,
    triage_level: str = "HIGH",
    triage_method: str = "hybrid",
    age_seconds: float = 10.0,
) -> TriageIn:
    return TriageIn(
        id=triage_id or uuid.uuid4(),
        incident_id=incident_id or uuid.uuid4(),
        triage_level=triage_level,
        response_tier="state",
        priority_score=85,
        estimated_response_minutes=20,
        resource_requirements={"drones": 2, "personnel": 4, "equipment": ["boat"]},
        suggested_assets=["quadcopter", "boat"],
        triage_method=triage_method,
        rule_matched="flood_high",
        ml_confidence=0.87 if triage_method == "hybrid" else None,
        triaged_at=datetime.now(UTC) - timedelta(seconds=age_seconds),
    )


@dataclass
class ApiBundle:
    client: httpx.AsyncClient
    sf: async_sessionmaker[AsyncSession]
    engine: AsyncEngine
    publisher: FakePublisher
    s1: FakeS1Client
    s9: FakeS9Client
    settings: Settings


@pytest.fixture
async def db_sf(tmp_path: Path) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    db_file = tmp_path / "test_s2.db"
    engine, sf = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield sf
    finally:
        await engine.dispose()


@pytest.fixture
async def api_bundle(tmp_path: Path) -> AsyncGenerator[ApiBundle, None]:
    reset_sla_state()
    db_file = tmp_path / "test_s2_api.db"
    settings = Settings(
        S2_ENV="dev",
        S2_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S2_API_KEY=TEST_API_KEY,
        S2_EVENT_BUS_MODE="kafka",
        S2_OUTBOX_ENABLED=False,
        S2_SLA_SWEEPER_ENABLED=True,
        S2_SLA_SWEEPER_INTERVAL_SECONDS=10.0,
    )
    pub = FakePublisher()
    s1 = FakeS1Client()
    s9 = FakeS9Client()
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([pub]),
        consumer_override=CompositeConsumer([NullConsumer()]),
        s1_client_override=s1,  # type: ignore[arg-type]
        s9_client_override=s9,  # type: ignore[arg-type]
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield ApiBundle(
                client=client,
                sf=app.state.session_factory,
                engine=app.state.engine,
                publisher=pub,
                s1=s1,
                s9=s9,
                settings=settings,
            )
    reset_sla_state()


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = TEST_API_KEY) -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make
