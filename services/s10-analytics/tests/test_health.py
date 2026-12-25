"""Tests for S10 /health degradation conditions and /metrics endpoint."""

from datetime import UTC, datetime, timedelta

from app.aggregation.refresher import set_refresh_state_for_test
from tests.conftest import ApiBundle


async def test_health_ok_when_all_dependencies_healthy(api_bundle: ApiBundle) -> None:
    set_refresh_state_for_test(last_run_at=datetime.now(UTC), last_run_result="ok")
    resp = await api_bundle.client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["s3_reachable"] == "ok"
    assert body["consumers"] == {"kafka": "running", "nats": "disabled"}
    assert body["rollup_refresh"]["stale"] is False


async def test_health_degraded_when_rollup_refresh_stale(api_bundle: ApiBundle) -> None:
    stale_time = datetime.now(UTC) - timedelta(seconds=1200)
    set_refresh_state_for_test(last_run_at=stale_time, last_run_result="ok")
    resp = await api_bundle.client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["rollup_refresh"]["stale"] is True


async def test_health_degraded_when_consumer_stopped(api_bundle: ApiBundle) -> None:
    api_bundle.consumer.set_status("kafka", "stopped")
    resp = await api_bundle.client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["consumers"]["kafka"] == "stopped"


async def test_health_degraded_when_s3_unreachable(api_bundle: ApiBundle) -> None:
    api_bundle.s3_client.healthy = False
    resp = await api_bundle.client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["s3_reachable"] == "fail"


async def test_metrics_endpoint_exposes_s10_prefix(api_bundle: ApiBundle) -> None:
    resp = await api_bundle.client.get("/metrics")
    assert resp.status_code == 200
    assert "s10_events_consumed_total" in resp.text
    assert "s10_raw_events_written_total" in resp.text
    assert "s10_rollup_refresh_runs_total" in resp.text
