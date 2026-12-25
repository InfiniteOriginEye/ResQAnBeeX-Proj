"""Tests for S6 DLQ replay, delete, bulk replay, concurrency, metrics, and rate limiting."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from app.metrics import DLQ_DELETES_TOTAL, DLQ_REPLAYS_TOTAL
from app.models import IntegrationDlq, IntegrationOutbox
from app.outbox import sweep_outbox_once

HEADERS = {"X-API-Key": "dev-key-change-me"}


async def _seed(
    sf, *, err="kafka err", topic="dispatch.blocked", offset_sec=0
) -> tuple[uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC)
    did, dec_id, inc_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with sf() as s:
        s.add(
            IntegrationDlq(
                id=did,
                dispatch_decision_id=dec_id,
                incident_id=inc_id,
                topic=topic,
                payload={"id": str(dec_id), "incident_id": str(inc_id)},
                attempts=10,
                last_error=err,
                created_at=now - timedelta(minutes=5),
                failed_at=now - timedelta(seconds=offset_sec),
            )
        )
        await s.commit()
    return did, dec_id


async def test_s6_replay_preserves_topic_and_sweeper(api_client):
    app = api_client._transport.app
    sf, pub = app.state.session_factory, app.state.publisher
    did, dec_id = await _seed(sf, topic="dispatch.blocked")
    before = DLQ_REPLAYS_TOTAL.labels(result="ok")._value.get()

    assert (await api_client.post(f"/api/v1/admin/dlq/{did}/replay")).status_code == 401
    r = await api_client.post(f"/api/v1/admin/dlq/{did}/replay", headers=HEADERS)
    assert r.status_code == 200 and r.json()["outcome"] == "requeued"
    assert DLQ_REPLAYS_TOTAL.labels(result="ok")._value.get() == before + 1

    async with sf() as s:
        row = await s.get(IntegrationOutbox, did)
        assert (
            row is not None
            and row.topic == "dispatch.blocked"
            and row.dispatch_decision_id == dec_id
        )

    stats = await sweep_outbox_once(sf, pub, backoff_seconds=[0.0])
    assert stats["published"] == 1


async def test_s6_delete_bulk_concurrency_and_ratelimit(api_client):
    sf = api_client._transport.app.state.session_factory
    d1, _ = await _seed(sf, err="kafka 1", offset_sec=200)
    await _seed(sf, err="kafka 2", offset_sec=100)
    await _seed(sf, err="nats 3", offset_sec=50)

    before_del = DLQ_DELETES_TOTAL._value.get()
    assert (await api_client.delete(f"/api/v1/admin/dlq/{d1}", headers=HEADERS)).status_code == 200
    assert DLQ_DELETES_TOTAL._value.get() == before_del + 1

    # Exceeds max_entries -> 422
    await _seed(sf, err="kafka 4", offset_sec=80)
    over = await api_client.post(
        "/api/v1/admin/dlq/bulk-replay",
        json={"error_contains": "kafka", "max_entries": 1},
        headers=HEADERS,
    )
    assert over.status_code == 422

    ok = await api_client.post(
        "/api/v1/admin/dlq/bulk-replay",
        json={"error_contains": "kafka", "max_entries": 5},
        headers=HEADERS,
    )
    assert ok.status_code == 200 and ok.json()["replayed"] == 2

    race_id, _ = await _seed(sf)
    r1, r2 = await asyncio.gather(
        api_client.post(f"/api/v1/admin/dlq/{race_id}/replay", headers=HEADERS),
        api_client.post(f"/api/v1/admin/dlq/{race_id}/replay", headers=HEADERS),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes[0] == 200 and codes[1] in {404, 409}

    # Bulk rate limit: 2 already used; 3rd ok, 4th -> 429
    r3 = await api_client.post(
        "/api/v1/admin/dlq/bulk-replay", json={"max_entries": 5}, headers=HEADERS
    )
    r4 = await api_client.post(
        "/api/v1/admin/dlq/bulk-replay", json={"max_entries": 5}, headers=HEADERS
    )
    assert r3.status_code == 200 and r4.status_code == 429
