"""Shared fixtures, fakes, and isolated SQLite async DB for S3 tests."""

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.clients.s1_client import FetchFailed, IncidentNotFound
from app.config import SERVICE_ROOT, Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base, create_engine_and_sessionmaker
from app.fleet.registry import BaseInfo, FleetRegistry, load_bases_registry
from app.main import create_app
from app.models import DroneReservation, Mission, MissionEvent
from app.publishers.composite import CompositePublisher
from app.schemas import IncidentIn
from app.sweeper import reset_sweeper_state


class FakeNatsPublisher:
    name = "nats"
    topic = "mission.assigned"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.partition_keys: list[tuple[str, str | None]] = []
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
            raise RuntimeError(f"FakeNats failure #{self.calls}")
        topic = topic_override or self.topic
        self.events.append((topic, event))
        self.partition_keys.append((topic, partition_key))


class FakeKafkaPublisher:
    name = "kafka"
    topic = "mission.assigned"

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.partition_keys: list[tuple[str, str | None]] = []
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
            raise RuntimeError(f"FakeKafka failure #{self.calls}")
        topic = topic_override or self.topic
        self.events.append((topic, event))
        self.partition_keys.append((topic, partition_key))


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

    async def run(self, on_dispatch) -> None:
        return None


@pytest.fixture
def bases_yaml() -> Path:
    return SERVICE_ROOT / "config" / "bases.yaml"


@pytest.fixture
def full_registry(bases_yaml: Path) -> FleetRegistry:
    return load_bases_registry(bases_yaml)


@pytest.fixture
def small_registry() -> FleetRegistry:
    """Compact test base (8 quadcopters, 4 heavy_lift, 10 medics, boat/medical_kit)."""
    return FleetRegistry(
        {
            "base-delhi-01": BaseInfo(
                id="base-delhi-01",
                name="Delhi Test Base",
                latitude=28.6139,
                longitude=77.2090,
                fleet={
                    "drone": {"quadcopter": 8, "heavy_lift": 4},
                    "personnel": {"medic": 10},
                    "equipment": {"boat": 4, "medical_kit": 10},
                },
            )
        }
    )


@pytest.fixture
async def db_session_factory(
    tmp_path: Path,
) -> AsyncGenerator[tuple[AsyncEngine, async_sessionmaker[AsyncSession]], None]:
    db_file = tmp_path / "test_s3.db"
    engine, factory = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine, factory
    finally:
        await engine.dispose()


async def backdate_mission_assigned_at(
    mission_id: uuid.UUID,
    minutes_ago: float,
    session: AsyncSession,
) -> None:
    """Backdate a mission's assigned_at timestamp for timeout sweeper tests."""
    await session.execute(
        update(Mission)
        .where(Mission.id == mission_id)
        .values(assigned_at=datetime.now(UTC) - timedelta(minutes=minutes_ago))
    )
    await session.commit()


async def backdate_last_touched_at(
    mission_id: uuid.UUID,
    minutes_ago: float,
    session: AsyncSession,
) -> None:
    """Backdate a mission's last_touched_at timestamp for heartbeat/sweeper tests."""
    await session.execute(
        update(Mission)
        .where(Mission.id == mission_id)
        .values(last_touched_at=datetime.now(UTC) - timedelta(minutes=minutes_ago))
    )
    await session.commit()


async def backdate_in_progress_at(
    mission_id: uuid.UUID,
    minutes_ago: float,
    session: AsyncSession,
) -> None:
    """Backdate a mission's in_progress_at timestamp for lifecycle tests."""
    await session.execute(
        update(Mission)
        .where(Mission.id == mission_id)
        .values(in_progress_at=datetime.now(UTC) - timedelta(minutes=minutes_ago))
    )
    await session.commit()


async def make_in_progress_mission(
    session: AsyncSession,
    *,
    minutes_ago: float = 180.0,
    touch_minutes_ago: float | None = None,
    reservations: int = 2,
    base_id: str = "base-delhi-01",
    unit_index_offset: int = 0,
) -> Mission:
    """Create a mission in in_progress state with optional independent last_touched_at age."""
    now = datetime.now(UTC)
    started_at = now - timedelta(minutes=minutes_ago)
    touched_at = (
        started_at if touch_minutes_ago is None else now - timedelta(minutes=touch_minutes_ago)
    )
    mission = Mission(
        id=uuid.uuid4(),
        dispatch_decision_id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        triage_result_id=uuid.uuid4(),
        status="in_progress",
        nearest_base=base_id,
        waypoints=[],
        assignments=[],
        estimated_arrival_seconds=600,
        assigned_at=started_at,
        in_progress_at=started_at,
        last_touched_at=touched_at,
        created_at=started_at,
    )
    session.add(mission)
    for i in range(reservations):
        session.add(
            DroneReservation(
                id=uuid.uuid4(),
                mission_id=mission.id,
                base_id=base_id,
                unit_type="drone",
                unit_subtype="quadcopter",
                unit_index=unit_index_offset + i + 1,
                status="reserved",
                reserved_at=started_at,
            )
        )
    await session.commit()
    await session.refresh(mission)
    return mission


async def make_stuck_mission(
    session: AsyncSession,
    *,
    minutes_ago: float = 180.0,
    reservations: int = 3,
    status: str = "assigned",
    base_id: str = "base-delhi-01",
    unit_index_offset: int = 0,
) -> Mission:
    """Create a mission with N reserved units and assigned_at backdated by minutes_ago."""
    assigned_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    mission = Mission(
        id=uuid.uuid4(),
        dispatch_decision_id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        triage_result_id=uuid.uuid4(),
        status=status,
        nearest_base=base_id,
        waypoints=[],
        assignments=[],
        estimated_arrival_seconds=600,
        assigned_at=assigned_at,
        created_at=assigned_at,
    )
    session.add(mission)
    res_status = "reserved" if status == "assigned" else "released"
    for i in range(reservations):
        session.add(
            DroneReservation(
                id=uuid.uuid4(),
                mission_id=mission.id,
                base_id=base_id,
                unit_type="drone",
                unit_subtype="quadcopter",
                unit_index=unit_index_offset + i + 1,
                status=res_status,
                reserved_at=assigned_at,
                released_at=None if res_status == "reserved" else assigned_at,
            )
        )
    await session.commit()
    await session.refresh(mission)
    return mission


@pytest.fixture
async def api_client(tmp_path: Path, bases_yaml: Path) -> AsyncGenerator[AsyncClient, None]:
    reset_sweeper_state()
    db_file = tmp_path / "test_s3_api.db"
    settings = Settings(
        S3_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S3_BASES_YAML_PATH=str(bases_yaml),
        S3_EVENT_BUS_MODE="both",
        S3_OUTBOX_ENABLED=False,
        S3_TIMEOUT_SWEEPER_ENABLED=False,
    )
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    cons = CompositeConsumer([FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")])
    s1 = FakeS1Client(healthy=True)
    app = create_app(
        settings_override=settings,
        publisher_override=pub,
        consumer_override=cons,
        s1_client_override=s1,
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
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


async def backdate_timeout_override_at(
    mission_id: uuid.UUID,
    minutes_ago: float,
    session: AsyncSession,
) -> None:
    """Set timeout_override_at into the past (or negative minutes_ago for future)."""
    await session.execute(
        update(Mission)
        .where(Mission.id == mission_id)
        .values(timeout_override_at=datetime.now(UTC) - timedelta(minutes=minutes_ago))
    )
    await session.commit()


async def make_mission_with_events(
    session: AsyncSession,
    *,
    minutes_ago: float = 30.0,
    reservations: int = 1,
    status: str = "assigned",
    base_id: str = "base-delhi-01",
    unit_index_offset: int = 0,
) -> Mission:
    """Create a mission with an initial 'assigned' (or 'rejected') MissionEvent."""
    m = await make_stuck_mission(
        session,
        minutes_ago=minutes_ago,
        reservations=reservations,
        status=status,
        base_id=base_id,
        unit_index_offset=unit_index_offset,
    )
    ev_type = "rejected" if status == "rejected" else "assigned"
    session.add(
        MissionEvent(
            id=uuid.uuid4(),
            mission_id=m.id,
            event_type=ev_type,
            actor="pipeline",
            event_data={"dispatch_decision_id": str(m.dispatch_decision_id)},
            created_at=m.assigned_at or m.created_at,
        )
    )
    await session.commit()
    return m


__all__ = [
    "FakeConsumer",
    "FakeKafkaPublisher",
    "FakeNatsPublisher",
    "FakeS1Client",
    "FetchFailed",
    "backdate_in_progress_at",
    "backdate_last_touched_at",
    "backdate_mission_assigned_at",
    "backdate_timeout_override_at",
    "make_in_progress_mission",
    "make_mission_with_events",
    "make_stuck_mission",
]
