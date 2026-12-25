"""Tests for S4/S5 /health degradation conditions and /metrics endpoint."""

from app.service import record_consumer_dlq
from tests.conftest import TEST_API_KEY, ApiBundle


async def test_health_ok_and_drones_summary(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    await api_bundle.client.post(
        "/api/v1/drones",
        headers=headers,
        json={"id": "D-H1", "model": "quad", "base_id": "base-delhi-01"},
    )
    resp = await api_bundle.client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["s3_reachable"] == "ok"
    assert body["drones"] == {"total": 1, "busy": 0, "idle": 1, "offline": 0}
    assert body["auto_complete_enabled"] is True


async def test_health_degraded_when_s3_unreachable(api_bundle: ApiBundle) -> None:
    api_bundle.s3_client.healthy = False
    body = (await api_bundle.client.get("/health")).json()
    assert body["status"] == "degraded"
    assert body["s3_reachable"] == "fail"


async def test_health_degraded_when_consumer_stopped(api_bundle: ApiBundle) -> None:
    api_bundle.consumer.set_status("kafka", "stopped")
    body = (await api_bundle.client.get("/health")).json()
    assert body["status"] == "degraded"
    assert body["consumers"]["kafka"] == "stopped"


async def test_health_degraded_when_dlq_recent(api_bundle: ApiBundle) -> None:
    async with api_bundle.session_factory() as session:
        await record_consumer_dlq(
            session, bus="kafka", topic="mission.started", raw_bytes=b"bad", error="invalid_json"
        )
    body = (await api_bundle.client.get("/health")).json()
    assert body["status"] == "degraded"
    assert body["dlq"]["total"] == 1
    assert body["dlq"]["recent"] == 1


async def test_metrics_exposes_s45_prefix(api_bundle: ApiBundle) -> None:
    resp = await api_bundle.client.get("/metrics")
    assert resp.status_code == 200
    for name in (
        "s45_telemetry_received_total",
        "s45_dispatch_orders_created_total",
        "s45_missions_auto_completed_total",
        "s45_events_consumed_total",
    ):
        assert name in resp.text
