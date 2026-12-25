"""Shared fixtures, fakes, and isolated SQLite async DB for S6 tests."""

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.clients.s1_client import FetchFailed, IncidentNotFound
from app.config import SERVICE_ROOT, Settings
from app.consumers.composite import CompositeConsumer
from app.consumers.fleet_state_consumer import CompositeFleetStateConsumer
from app.db import Base, create_engine_and_sessionmaker
from app.main import create_app
from app.models import Hazard, Resource, deterministic_resource_id
from app.publishers.composite import CompositePublisher
from app.schemas import IncidentIn, S3ConfigResponse, S3FleetStateResponse, S3FleetStateSnapshot
from app.sources.seed import seed_from_yaml


class FakeNatsPublisher:
    name = "nats"
    topic = "dispatch.ready"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.fail_times = fail_times
        self.calls = 0

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any], topic_override: str | None = None) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"FakeNats failure #{self.calls}")
        self.events.append((topic_override or self.topic, event))


class FakeKafkaPublisher:
    name = "kafka"
    topic = "dispatch.ready"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.fail_times = fail_times
        self.calls = 0

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any], topic_override: str | None = None) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"FakeKafka failure #{self.calls}")
        self.events.append((topic_override or self.topic, event))


class FakeS1Client:
    def __init__(
        self,
        incidents: dict[str, IncidentIn] | None = None,
        *,
        healthy: bool = True,
        raise_exc: Exception | None = None,
    ) -> None:
        self.incidents = incidents or {}
        self.healthy = healthy
        self.raise_exc = raise_exc

    async def probe_health(self) -> bool:
        return self.healthy

    async def fetch_incident(self, incident_id: uuid.UUID | str) -> IncidentIn:
        if self.raise_exc is not None:
            raise self.raise_exc
        key = str(incident_id)
        if key not in self.incidents:
            raise IncidentNotFound(f"S1 incident {key} not found")
        return self.incidents[key]


class FakeS3Client:
    def __init__(
        self,
        response: S3FleetStateResponse | None = None,
        *,
        config_response: S3ConfigResponse | None = None,
        fail_times: int = 0,
        raise_exc: Exception | None = None,
    ) -> None:
        self.response = response or S3FleetStateResponse(
            snapshot_at=datetime.now(UTC),
            bases=[
                S3FleetStateSnapshot(
                    base_id="base-delhi-01",
                    reserved_by_subtype={"drone:quadcopter": 0},
                )
            ],
        )
        self.config_response = config_response or S3ConfigResponse(bases=[])
        self.fail_times = fail_times
        self.raise_exc = raise_exc
        self.calls = 0

    async def fetch_fleet_state(self) -> S3FleetStateResponse:
        self.calls += 1
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.calls <= self.fail_times:
            raise FetchFailed(f"FakeS3 failure #{self.calls}")
        return self.response

    async def fetch_config(self) -> S3ConfigResponse:
        self.calls += 1
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.calls <= self.fail_times:
            raise FetchFailed(f"FakeS3 config failure #{self.calls}")
        return self.config_response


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

    async def run(self, on_triage) -> None:
        return None


class FakeFleetStateConsumer:
    def __init__(self, name: str = "fleet_state_kafka", state: str = "running") -> None:
        self.name = name
        self.is_running = state == "running"
        self._state = state

    def status(self) -> str:
        return self._state

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def run(self, on_fleet_state) -> None:
        return None


def make_resource(
    base_id: str,
    lat: float,
    lon: float,
    rtype: str,
    subtype: str,
    qty: int,
    availability: str = "available",
    reserved_quantity: int = 0,
) -> Resource:
    now = datetime.now(UTC)
    return Resource(
        id=deterministic_resource_id(base_id, rtype, subtype),
        base_id=base_id,
        base_name=f"Base {base_id}",
        latitude=lat,
        longitude=lon,
        resource_type=rtype,
        resource_subtype=subtype,
        quantity=qty,
        reserved_quantity=reserved_quantity,
        availability=availability,
        created_at=now,
        updated_at=now,
    )


def make_hazard(
    hz_id: str,
    hz_type: str,
    lat: float,
    lon: float,
    radius_km: float,
    severity: str,
) -> Hazard:
    now = datetime.now(UTC)
    return Hazard(
        id=hz_id,
        hazard_type=hz_type,
        latitude=lat,
        longitude=lon,
        radius_km=radius_km,
        severity=severity,
        started_at=now,
        expected_end_at=now,
        description=f"Test hazard {hz_id}",
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def resources_yaml() -> Path:
    return SERVICE_ROOT / "config" / "resources.yaml"


@pytest.fixture
def hazards_yaml() -> Path:
    return SERVICE_ROOT / "config" / "hazards.yaml"


@pytest.fixture
async def db_session_factory(
    tmp_path: Path,
) -> AsyncGenerator[tuple[AsyncEngine, async_sessionmaker[AsyncSession]], None]:
    db_file = tmp_path / "test_s6.db"
    engine, factory = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine, factory
    finally:
        await engine.dispose()


@pytest.fixture
async def seeded_factory(
    db_session_factory,
    resources_yaml: Path,
    hazards_yaml: Path,
) -> async_sessionmaker[AsyncSession]:
    _, factory = db_session_factory
    async with factory() as session:
        await seed_from_yaml(session, resources_yaml, hazards_yaml)
    return factory


@pytest.fixture
async def api_client(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
) -> AsyncGenerator[AsyncClient, None]:
    db_file = tmp_path / "test_s6_api.db"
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
            FakeFleetStateConsumer("fleet_state_kafka", "running"),
            FakeFleetStateConsumer("fleet_state_nats", "running"),
        ]
    )
    s1 = FakeS1Client(healthy=True)
    app = create_app(
        settings_override=settings,
        publisher_override=pub,
        consumer_override=cons,
        fleet_state_consumer_override=fs_cons,
        s1_client_override=s1,
        s3_client_override=FakeS3Client(),
        start_background_tasks=False,
        seed_on_startup=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            await seed_from_yaml(session, resources_yaml, hazards_yaml)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac


@pytest.fixture
def role_headers():
    def _make(role: str | None = None, api_key: str = "dev-key-change-me") -> dict[str, str]:
        hdrs = {"X-API-Key": api_key}
        if role is not None:
            hdrs["X-Role"] = role
        return hdrs

    return _make


__all__ = [
    "FakeConsumer",
    "FakeKafkaPublisher",
    "FakeNatsPublisher",
    "FakeS1Client",
    "FakeS3Client",
    "FetchFailed",
    "make_hazard",
    "make_resource",
]
