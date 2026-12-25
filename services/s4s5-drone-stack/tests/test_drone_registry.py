"""Tests for S4 drone registry, upsert, auto-register, and status transitions."""

import uuid
from datetime import UTC, datetime

from app.command.dispatcher import create_dispatch_order
from app.command.progress import handle_drone_telemetry_event
from tests.conftest import TEST_API_KEY, ApiBundle, FakeS3Client


def _tel_payload(drone_id: str) -> dict:
    return {
        "drone_id": drone_id,
        "mission_id": None,
        "timestamp": datetime.now(UTC).isoformat(),
        "latitude": 28.6139,
        "longitude": 77.2090,
        "altitude_m": 100.0,
        "battery_pct": 88.0,
        "status": "idle",
        "sensor_data": {},
    }


async def test_register_upsert_list_and_get_drone(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    c = api_bundle.client

    r1 = await c.post(
        "/api/v1/drones",
        headers=headers,
        json={
            "id": "DRONE-DELHI-001",
            "model": "quadcopter-v1",
            "base_id": "base-delhi-01",
            "capabilities": {"max_altitude_m": 400},
        },
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "idle"

    # Upsert same ID with new model
    r2 = await c.post(
        "/api/v1/drones",
        headers=headers,
        json={
            "id": "DRONE-DELHI-001",
            "model": "quadcopter-v2",
            "base_id": "base-delhi-01",
            "capabilities": {"max_altitude_m": 500},
        },
    )
    assert r2.status_code == 200
    assert r2.json()["model"] == "quadcopter-v2"

    # List & filter
    listed = (await c.get("/api/v1/drones?base_id=base-delhi-01&status=idle")).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == "DRONE-DELHI-001"

    other = (await c.get("/api/v1/drones?base_id=base-mumbai-01")).json()
    assert other["total"] == 0

    fetched = await c.get("/api/v1/drones/DRONE-DELHI-001")
    assert fetched.status_code == 200
    missing = await c.get("/api/v1/drones/DOES-NOT-EXIST")
    assert missing.status_code == 404


async def test_telemetry_unknown_drone_auto_registers_when_enabled(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    r = await api_bundle.client.post(
        "/api/v1/telemetry", headers=headers, json=_tel_payload("DRONE-AUTO-999")
    )
    assert r.status_code == 201
    assert r.json()["warning"] == "auto_registered"

    got = await api_bundle.client.get("/api/v1/drones/DRONE-AUTO-999")
    assert got.status_code == 200


async def test_telemetry_unknown_drone_returns_404_when_auto_register_disabled(
    api_bundle: ApiBundle,
) -> None:
    api_bundle.settings.auto_register_on_unknown = False
    headers = {"X-API-Key": TEST_API_KEY}
    r = await api_bundle.client.post(
        "/api/v1/telemetry", headers=headers, json=_tel_payload("DRONE-UNKNOWN-404")
    )
    assert r.status_code == 404


async def test_drone_status_transitions_idle_busy_idle(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    await api_bundle.client.post(
        "/api/v1/drones",
        headers=headers,
        json={"id": "DRONE-TX-1", "model": "quad", "base_id": "base-delhi-01"},
    )
    assert (await api_bundle.client.get("/api/v1/drones/DRONE-TX-1")).json()["status"] == "idle"

    mission_id = uuid.uuid4()
    async with api_bundle.session_factory() as session:
        await create_dispatch_order(
            session, mission_id=mission_id, drone_ids=["DRONE-TX-1"], base_id="base-delhi-01"
        )
    assert (await api_bundle.client.get("/api/v1/drones/DRONE-TX-1")).json()["status"] == "busy"

    async with api_bundle.session_factory() as session:
        await handle_drone_telemetry_event(
            {
                "drone_id": "DRONE-TX-1",
                "mission_id": str(mission_id),
                "status": "arrived",
                "battery_pct": 70.0,
                "timestamp": datetime.now(UTC).isoformat(),
            },
            session,
            s3_client=FakeS3Client(complete_result=True),
            auto_complete_on_arrival=True,
        )
    assert (await api_bundle.client.get("/api/v1/drones/DRONE-TX-1")).json()["status"] == "idle"
