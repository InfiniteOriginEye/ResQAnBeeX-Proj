"""Tests for S6 /health config_drift block and grace-period degradation rules."""

from datetime import UTC, datetime, timedelta

from app.config_drift import reset_config_drift_state, set_config_drift_state_for_test
from app.schemas import ConfigDriftItem

DRIFT_ITEM = ConfigDriftItem(
    base_id="base-delhi-01",
    unit_type="drone",
    unit_subtype="quadcopter",
    s3_quantity=10,
    s6_quantity=8,
    drift_type="quantity_mismatch",
)
KEY = ("base-delhi-01", "drone", "quadcopter")


async def test_health_config_drift_grace_and_fetch_error_matrix(api_client):
    now = datetime.now(UTC)

    # 1. Clean -> ok
    reset_config_drift_state()
    r = await api_client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["config_drift"]["drifted"] is False

    # 2. Drift within grace period (< 300s) -> ok
    set_config_drift_state_for_test(
        last_checked_at=now,
        last_check_result="drift",
        items=[DRIFT_ITEM],
        first_detected_at={KEY: now - timedelta(seconds=100)},
    )
    r2 = await api_client.get("/health")
    assert r2.json()["status"] == "ok"
    assert r2.json()["config_drift"]["drifted"] is True
    assert r2.json()["config_drift"]["grace_period_exceeded"] is False

    # 3. Drift past grace period (> 300s) -> degraded
    set_config_drift_state_for_test(
        last_checked_at=now,
        last_check_result="drift",
        items=[DRIFT_ITEM],
        first_detected_at={KEY: now - timedelta(seconds=400)},
    )
    r3 = await api_client.get("/health")
    assert r3.json()["status"] == "degraded"
    assert r3.json()["config_drift"]["grace_period_exceeded"] is True

    # 4. fetch_error with no drift -> ok
    set_config_drift_state_for_test(last_checked_at=now, last_check_result="fetch_error", items=[])
    r4 = await api_client.get("/health")
    assert r4.json()["status"] == "ok"
    assert r4.json()["config_drift"]["last_check_result"] == "fetch_error"

    # 5. fetch_error WITH old drift past grace -> degraded (grace governs)
    set_config_drift_state_for_test(
        last_checked_at=now,
        last_check_result="fetch_error",
        items=[DRIFT_ITEM],
        first_detected_at={KEY: now - timedelta(seconds=400)},
    )
    r5 = await api_client.get("/health")
    assert r5.json()["status"] == "degraded"
    assert r5.json()["config_drift"]["drifted"] is True
