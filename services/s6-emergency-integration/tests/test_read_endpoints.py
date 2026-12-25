"""Tests for S6 read-only map endpoints: GET /api/v1/bases and GET /api/v1/hazards."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.consumers.fleet_state_consumer import CompositeFleetStateConsumer
from app.db import Base
from app.main import create_app
from app.models import Hazard, Resource
from app.publishers.composite import CompositePublisher
from app.sources.seed import seed_from_yaml
from tests.conftest import (
    FakeConsumer,
    FakeFleetStateConsumer,
    FakeKafkaPublisher,
    FakeNatsPublisher,
    FakeS1Client,
    FakeS3Client,
)


async def _make_test_app(tmp_path: Path, resources_yaml: Path, hazards_yaml: Path):
    db_file = tmp_path / "test_read_endpoints.db"
    settings = Settings(
        S6_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S6_RESOURCES_YAML_PATH=str(resources_yaml),
        S6_HAZARDS_YAML_PATH=str(hazards_yaml),
        S6_EVENT_BUS_MODE="both",
        S6_OUTBOX_ENABLED=False,
        S6_FLEET_SYNC_ENABLED=False,
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer(
            [FakeConsumer("kafka", "running"), FakeConsumer("nats", "running")]
        ),
        fleet_state_consumer_override=CompositeFleetStateConsumer(
            [
                FakeFleetStateConsumer("fleet_state_kafka", "running"),
                FakeFleetStateConsumer("fleet_state_nats", "running"),
            ]
        ),
        s1_client_override=FakeS1Client(healthy=True),
        s3_client_override=FakeS3Client(),
        start_background_tasks=False,
        seed_on_startup=False,
    )
    return app


async def test_get_bases_returns_all_seven_seeded_bases_sorted(api_client: AsyncClient):
    resp = await api_client.get("/api/v1/bases")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"items", "total"}
    assert body["total"] == 7
    ids = [b["id"] for b in body["items"]]
    assert (
        ids
        == sorted(ids)
        == [
            "base-bengaluru-01",
            "base-chennai-01",
            "base-delhi-01",
            "base-hyderabad-01",
            "base-kolkata-01",
            "base-mumbai-01",
            "base-pune-01",
        ]
    )

    delhi = next(b for b in body["items"] if b["id"] == "base-delhi-01")
    assert set(delhi.keys()) == {
        "id",
        "name",
        "latitude",
        "longitude",
        "resources",
        "total_units",
        "total_reserved",
    }
    assert isinstance(delhi["resources"], dict)
    assert set(delhi["resources"].keys()) >= {"drone", "personnel", "equipment"}
    assert delhi["resources"]["drone"]["quadcopter"] == {
        "quantity": 10,
        "reserved_quantity": 0,
    }
    assert delhi["resources"]["drone"]["heavy_lift"] == {
        "quantity": 4,
        "reserved_quantity": 0,
    }
    assert delhi["resources"]["personnel"]["medic"] == {
        "quantity": 20,
        "reserved_quantity": 0,
    }

    expected_units = sum(
        entry["quantity"] for type_map in delhi["resources"].values() for entry in type_map.values()
    )
    expected_reserved = sum(
        entry["reserved_quantity"]
        for type_map in delhi["resources"].values()
        for entry in type_map.values()
    )
    assert delhi["total_units"] == expected_units
    assert delhi["total_reserved"] == expected_reserved == 0


async def test_get_bases_reflects_reserved_quantity(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
):
    app = await _make_test_app(tmp_path, resources_yaml, hazards_yaml)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            await seed_from_yaml(session, resources_yaml, hazards_yaml)
            await session.execute(
                update(Resource)
                .where(
                    Resource.base_id == "base-delhi-01",
                    Resource.resource_type == "drone",
                    Resource.resource_subtype == "quadcopter",
                )
                .values(reserved_quantity=3)
            )
            await session.execute(
                update(Resource)
                .where(
                    Resource.base_id == "base-delhi-01",
                    Resource.resource_type == "personnel",
                    Resource.resource_subtype == "medic",
                )
                .values(reserved_quantity=5)
            )
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/api/v1/bases")

    assert resp.status_code == 200
    body = resp.json()
    delhi = next(b for b in body["items"] if b["id"] == "base-delhi-01")
    mumbai = next(b for b in body["items"] if b["id"] == "base-mumbai-01")
    assert delhi["resources"]["drone"]["quadcopter"] == {
        "quantity": 10,
        "reserved_quantity": 3,
    }
    assert delhi["resources"]["personnel"]["medic"] == {
        "quantity": 20,
        "reserved_quantity": 5,
    }
    assert delhi["total_reserved"] == 8
    assert mumbai["total_reserved"] == 0


async def test_get_hazards_all_seeded_sorted(api_client: AsyncClient):
    resp = await api_client.get("/api/v1/hazards?active_only=false")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"items", "total"}
    assert body["total"] == 8
    ids = [h["id"] for h in body["items"]]
    assert ids == sorted(ids)
    assert "hz-fire-mumbai-01" in ids and "hz-weather-delhi-01" in ids
    assert "hz-cyclone-chennai-01" in ids and "hz-industrial-pune-01" in ids

    fire = next(h for h in body["items"] if h["id"] == "hz-fire-mumbai-01")
    assert set(fire.keys()) == {
        "id",
        "type",
        "latitude",
        "longitude",
        "radius_km",
        "severity",
        "started_at",
        "expected_end_at",
        "description",
    }
    assert fire["type"] == "fire"
    assert fire["severity"] == "high"
    assert fire["radius_km"] == 5.0


async def test_get_hazards_active_only_filters_expired(
    tmp_path: Path,
    resources_yaml: Path,
    hazards_yaml: Path,
):
    now = datetime.now(UTC)
    app = await _make_test_app(tmp_path, resources_yaml, hazards_yaml)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.session_factory() as session:
            await seed_from_yaml(session, resources_yaml, hazards_yaml)
            session.add_all(
                [
                    Hazard(
                        id="hz-active-future",
                        hazard_type="flood",
                        latitude=22.5,
                        longitude=88.3,
                        radius_km=12.0,
                        severity="critical",
                        started_at=now - timedelta(hours=1),
                        expected_end_at=now + timedelta(hours=6),
                        description="Active flood warning",
                        created_at=now,
                        updated_at=now,
                    ),
                    Hazard(
                        id="hz-expired-past",
                        hazard_type="storm",
                        latitude=13.0,
                        longitude=80.2,
                        radius_km=8.0,
                        severity="high",
                        started_at=now - timedelta(days=2),
                        expected_end_at=now - timedelta(hours=2),
                        description="Expired storm",
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            active_resp = await ac.get("/api/v1/hazards?active_only=true")
            default_resp = await ac.get("/api/v1/hazards")
            all_resp = await ac.get("/api/v1/hazards?active_only=false")

    assert active_resp.status_code == 200
    assert default_resp.status_code == 200
    assert all_resp.status_code == 200

    active_ids = [h["id"] for h in active_resp.json()["items"]]
    default_ids = [h["id"] for h in default_resp.json()["items"]]
    all_ids = [h["id"] for h in all_resp.json()["items"]]

    assert "hz-active-future" in active_ids
    assert "hz-expired-past" not in active_ids
    assert default_ids == active_ids
    assert all_resp.json()["total"] == 10
    assert "hz-fire-mumbai-01" in all_ids and "hz-weather-delhi-01" in all_ids


async def test_get_hazards_filter_by_severity(api_client: AsyncClient):
    resp_high = await api_client.get("/api/v1/hazards?active_only=false&severity=high")
    assert resp_high.status_code == 200
    body_high = resp_high.json()
    assert body_high["total"] == 3
    assert "hz-fire-mumbai-01" in [h["id"] for h in body_high["items"]]

    resp_upper = await api_client.get("/api/v1/hazards?active_only=false&severity=LOW")
    assert resp_upper.status_code == 200
    body_low = resp_upper.json()
    assert body_low["total"] == 2
    assert "hz-weather-delhi-01" in [h["id"] for h in body_low["items"]]

    resp_none = await api_client.get("/api/v1/hazards?active_only=false&severity=critical")
    assert resp_none.status_code == 200
    assert resp_none.json() == {"items": [], "total": 0}


async def test_get_hazards_active_only_defaults_to_true_with_seeded_past_dates(
    api_client: AsyncClient,
):
    """Legacy 2024 hazards excluded; 6 new multi-region active hazards returned."""
    resp = await api_client.get("/api/v1/hazards")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 6
    ids = [h["id"] for h in body["items"]]
    assert "hz-fire-mumbai-01" not in ids
    assert "hz-weather-delhi-01" not in ids
