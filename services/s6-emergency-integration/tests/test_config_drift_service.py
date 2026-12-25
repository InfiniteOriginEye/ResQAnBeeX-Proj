"""Tests for S6 config drift comparison, tracking, resolution, and fetch_error preservation."""

from datetime import UTC, datetime, timedelta

from app.clients.s1_client import FetchFailed
from app.config_drift import check_config_drift, reset_config_drift_state
from app.metrics import (
    CONFIG_DRIFT_CHECKS_TOTAL,
    CONFIG_DRIFT_DETECTED_GAUGE,
    CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE,
    CONFIG_DRIFT_ITEMS_GAUGE,
)
from app.schemas import S3BaseConfig, S3ConfigResponse
from tests.conftest import FakeS3Client, make_resource


async def test_drift_match_mismatch_missing_resolve_and_reappear(db_session_factory):
    reset_config_drift_state()
    _, sf = db_session_factory
    async with sf() as s:
        s.add_all(
            [
                make_resource("base-delhi-01", 28.6, 77.2, "drone", "quadcopter", 10),
                make_resource("base-delhi-01", 28.6, 77.2, "drone", "heavy_lift", 4),
            ]
        )
        await s.commit()

    # 1. Perfect match
    s3_ok = FakeS3Client(
        config_response=S3ConfigResponse(
            bases=[
                S3BaseConfig(
                    base_id="base-delhi-01",
                    fleet={"drone": {"quadcopter": 10, "heavy_lift": 4}},
                )
            ]
        )
    )
    t0 = datetime.now(UTC) - timedelta(minutes=10)
    r1 = await check_config_drift(s3_ok, sf, now=t0)
    assert r1.drifted is False and r1.items == []
    assert r1.last_check_result == "ok"
    assert CONFIG_DRIFT_DETECTED_GAUGE._value.get() == 0

    # 2. All 3 drift types at once: quantity_mismatch, missing_in_s6, missing_in_s3
    s3_drift = FakeS3Client(
        config_response=S3ConfigResponse(
            bases=[
                S3BaseConfig(
                    base_id="base-delhi-01",
                    fleet={"drone": {"quadcopter": 8}, "equipment": {"boat": 2}},
                )
            ]
        )
    )
    r2 = await check_config_drift(s3_drift, sf, now=t0 + timedelta(seconds=60))
    assert r2.drifted is True and len(r2.items) == 3
    by_type = {i.drift_type for i in r2.items}
    assert by_type == {"quantity_mismatch", "missing_in_s6", "missing_in_s3"}
    assert CONFIG_DRIFT_DETECTED_GAUGE._value.get() == 1
    assert CONFIG_DRIFT_ITEMS_GAUGE._value.get() == 3
    assert CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE.labels(drift_type="missing_in_s3")._value.get() == 1
    assert CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE.labels(drift_type="missing_in_s6")._value.get() == 1
    assert CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE.labels(drift_type="quantity_mismatch")._value.get() == 1

    # 3. Fetch error preserves previous drift items!
    before_err = CONFIG_DRIFT_CHECKS_TOTAL.labels(result="fetch_error")._value.get()
    s3_fail = FakeS3Client(raise_exc=FetchFailed("s3 down"))
    r3 = await check_config_drift(s3_fail, sf, now=t0 + timedelta(seconds=120))
    assert r3.last_check_result == "fetch_error"
    assert r3.drifted is True and len(r3.items) == 3
    assert r3.oldest_drift_age_seconds == 60
    assert CONFIG_DRIFT_CHECKS_TOTAL.labels(result="fetch_error")._value.get() == before_err + 1

    # 4. Resolve -> clears first_detected_at
    r4 = await check_config_drift(s3_ok, sf, now=t0 + timedelta(seconds=180))
    assert r4.drifted is False and r4.first_detected_at == []
    assert CONFIG_DRIFT_DETECTED_GAUGE._value.get() == 0

    # 5. Reappear -> fresh timestamp measured from T5
    t5 = t0 + timedelta(seconds=300)
    r5 = await check_config_drift(s3_drift, sf, now=t5)
    assert r5.drifted is True and r5.oldest_drift_age_seconds == 0
    assert all(entry.detected_at == t5 for entry in r5.first_detected_at)
