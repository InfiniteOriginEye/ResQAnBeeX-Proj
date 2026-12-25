"""Tests for S3 GET /api/v1/fleet-state bootstrap snapshot endpoint (Phase 11)."""

from datetime import datetime
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base
from app.main import create_app
from app.publishers.composite import CompositePublisher
from tests.conftest import (
    FakeConsumer,
    FakeKafkaPublisher,
    FakeNatsPublisher,
    FakeS1Client,
    make_stuck_mission,
)


async def test_fleet_state_empty_db_all_bases_zero(api_client: AsyncClient):
    resp = await api_client.get("/api/v1/fleet-state")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"snapshot_at", "bases"}

    # Timezone-aware ISO8601 timestamp
    assert body["snapshot_at"].endswith("Z") or "+" in body["snapshot_at"]
    parsed_ts = datetime.fromisoformat(body["snapshot_at"].replace("Z", "+00:00"))
    assert parsed_ts.tzinfo is not None

    ids = [b["base_id"] for b in body["bases"]]
    assert ids == [
        "base-bengaluru-01",
        "base-chennai-01",
        "base-delhi-01",
        "base-hyderabad-01",
        "base-kolkata-01",
        "base-mumbai-01",
        "base-pune-01",
    ]
    for base in body["bases"]:
        assert set(base.keys()) == {"base_id", "reserved_by_subtype"}
        assert "drone:quadcopter" in base["reserved_by_subtype"]
        assert "personnel:medic" in base["reserved_by_subtype"]
        assert all(v == 0 for v in base["reserved_by_subtype"].values())


async def test_fleet_state_reflects_active_reservations(tmp_path: Path, bases_yaml: Path):
    db_file = tmp_path / "test_fleet_state_api.db"
    settings = Settings(
        S3_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S3_BASES_YAML_PATH=str(bases_yaml),
        S3_EVENT_BUS_MODE="both",
        S3_OUTBOX_ENABLED=False,
        S3_TIMEOUT_SWEEPER_ENABLED=False,
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer(
            [FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")]
        ),
        s1_client_override=FakeS1Client(healthy=True),
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            await make_stuck_mission(
                session, minutes_ago=5, reservations=3, base_id="base-delhi-01"
            )
            await make_stuck_mission(
                session,
                minutes_ago=10,
                reservations=2,
                status="completed",
                base_id="base-mumbai-01",
            )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/api/v1/fleet-state")

    assert resp.status_code == 200
    body = resp.json()
    delhi = next(b for b in body["bases"] if b["base_id"] == "base-delhi-01")
    mumbai = next(b for b in body["bases"] if b["base_id"] == "base-mumbai-01")
    assert delhi["reserved_by_subtype"]["drone:quadcopter"] == 3
    assert delhi["reserved_by_subtype"]["drone:heavy_lift"] == 0
    assert all(v == 0 for v in mumbai["reserved_by_subtype"].values())
