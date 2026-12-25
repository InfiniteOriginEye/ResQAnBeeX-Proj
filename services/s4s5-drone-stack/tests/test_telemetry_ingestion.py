"""Tests for S4 telemetry ingestion, validation, flat bus publish, and metrics."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.metrics import TELEMETRY_RECEIVED_TOTAL
from app.models import TelemetryEvent
from tests.conftest import TEST_API_KEY, ApiBundle


async def test_telemetry_persists_and_publishes_flat_event(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    mission_id = uuid.uuid4()
    drone_id = f"DRONE-TEL-{uuid.uuid4().hex[:6]}"
    before = TELEMETRY_RECEIVED_TOTAL.labels(drone_id=drone_id)._value.get()

    payload = {
        "drone_id": drone_id,
        "mission_id": str(mission_id),
        "timestamp": datetime.now(UTC).isoformat(),
        "latitude": 28.6139,
        "longitude": 77.2090,
        "altitude_m": 120.5,
        "battery_pct": 85.2,
        "status": "flying",
        "sensor_data": {"thermal": 42.3},
    }
    resp = await api_bundle.client.post("/api/v1/telemetry", headers=headers, json=payload)
    assert resp.status_code == 201
    assert resp.json()["published_to_bus"] is True
    assert TELEMETRY_RECEIVED_TOTAL.labels(drone_id=drone_id)._value.get() == before + 1

    # Duplicate POST is NOT deduplicated by design
    resp2 = await api_bundle.client.post("/api/v1/telemetry", headers=headers, json=payload)
    assert resp2.status_code == 201
    assert TELEMETRY_RECEIVED_TOTAL.labels(drone_id=drone_id)._value.get() == before + 2

    async with api_bundle.session_factory() as session:
        cnt = await session.scalar(select(func.count(TelemetryEvent.id)))
    assert cnt == 2

    # Published event is FLAT (no {event, data} wrapper)
    assert len(api_bundle.publisher.events) == 2
    topic, event = api_bundle.publisher.events[0]
    assert topic == "drone.telemetry"
    assert "event" not in event and "data" not in event
    assert event["drone_id"] == drone_id
    assert event["mission_id"] == str(mission_id)
    assert "event_id" in event and "drone_registered_at" in event

    # Paginated query with filters
    listed = (
        await api_bundle.client.get(
            "/api/v1/telemetry", params={"drone_id": drone_id, "mission_id": str(mission_id)}
        )
    ).json()
    assert listed["total"] == 2
    assert len(listed["items"]) == 2


async def test_telemetry_validation_bounds_and_future_timestamp(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    base = {
        "drone_id": "DRONE-VAL-1",
        "timestamp": datetime.now(UTC).isoformat(),
        "latitude": 28.6,
        "longitude": 77.2,
        "altitude_m": 100.0,
        "battery_pct": 50.0,
        "status": "flying",
    }

    assert (
        await api_bundle.client.post(
            "/api/v1/telemetry", headers=headers, json={**base, "latitude": 95.0}
        )
    ).status_code == 422
    assert (
        await api_bundle.client.post(
            "/api/v1/telemetry", headers=headers, json={**base, "longitude": 190.0}
        )
    ).status_code == 422
    assert (
        await api_bundle.client.post(
            "/api/v1/telemetry", headers=headers, json={**base, "battery_pct": 105.0}
        )
    ).status_code == 422
    future_ts = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    assert (
        await api_bundle.client.post(
            "/api/v1/telemetry", headers=headers, json={**base, "timestamp": future_ts}
        )
    ).status_code == 422
    assert (await api_bundle.client.post("/api/v1/telemetry", json=base)).status_code == 401
