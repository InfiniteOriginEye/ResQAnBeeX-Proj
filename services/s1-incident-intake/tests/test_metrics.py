"""Tests verifying exact §4.6 Prometheus metrics increment on ingest, duplicate, and fail."""

from datetime import UTC, datetime, timedelta

from app.metrics import (
    EVENT_PUBLISH_ATTEMPTS_TOTAL,
    EVENT_PUBLISH_FAILURES_TOTAL,
    INCIDENTS_DUPLICATE_TOTAL,
    INCIDENTS_INGESTED_TOTAL,
)
from app.outbox import sweep_outbox_once
from app.publishers.composite import CompositePublisher
from tests.conftest import TEST_API_KEY, FakeKafkaPublisher, FakeNatsPublisher

AUTH_HEADERS = {"X-API-Key": TEST_API_KEY}


async def _noop_sleep(_seconds: float) -> None:
    return None


async def test_metrics_increment_on_ingest_dup_and_publish_failure(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    src = "metrics_exact_src"

    before_ing = INCIDENTS_INGESTED_TOTAL.labels(source=src, severity="high")._value.get()
    before_dup = INCIDENTS_DUPLICATE_TOTAL.labels(source=src)._value.get()
    before_fail = EVENT_PUBLISH_FAILURES_TOTAL.labels(bus="kafka")._value.get()
    before_att_fail = EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus="kafka", result="fail")._value.get()

    base = {
        "source": src,
        "channel": "112",
        "incident_type": "flood",
        "severity": "low",
        "title": "Metrics test",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
    }

    # 3 POSTs: 2 unique, 1 duplicate
    assert (
        await client.post(
            "/api/v1/incidents",
            json={**base, "source_event_id": "MET-1"},
            headers=AUTH_HEADERS,
        )
    ).status_code == 201
    assert (
        await client.post(
            "/api/v1/incidents",
            json={**base, "source_event_id": "MET-2"},
            headers=AUTH_HEADERS,
        )
    ).status_code == 201
    assert (
        await client.post(
            "/api/v1/incidents",
            json={**base, "source_event_id": "MET-1"},
            headers=AUTH_HEADERS,
        )
    ).status_code == 409

    # Force 1 failed Kafka publish cycle
    failing_pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher(fail_times=10)])
    await sweep_outbox_once(sf, failing_pub, backoff_seconds=[0.0], sleep_fn=_noop_sleep)

    after_ing = INCIDENTS_INGESTED_TOTAL.labels(source=src, severity="high")._value.get()
    after_dup = INCIDENTS_DUPLICATE_TOTAL.labels(source=src)._value.get()
    after_fail = EVENT_PUBLISH_FAILURES_TOTAL.labels(bus="kafka")._value.get()
    after_att_fail = EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus="kafka", result="fail")._value.get()

    assert after_ing == before_ing + 2
    assert after_dup == before_dup + 1
    assert after_fail >= before_fail + 1
    assert after_att_fail >= before_att_fail + 1

    metrics_resp = await client.get("/metrics")
    assert metrics_resp.status_code == 200
    text = metrics_resp.text
    for metric_name in (
        "s1_incidents_ingested_total",
        "s1_incidents_duplicate_total",
        "s1_event_publish_attempts_total",
        "s1_event_publish_failures_total",
        "s1_outbox_pending",
        "s1_dlq_depth",
        "s1_ingest_latency_seconds",
        "s1_websocket_connections",
    ):
        assert metric_name in text
