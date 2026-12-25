"""Tests for S1 DLQ replay, delete, bulk replay, metrics, concurrency, and rate limiting."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from app.metrics import DLQ_DELETES_TOTAL, DLQ_REPLAYS_TOTAL
from app.models import Incident, IncidentDlq, IncidentOutbox
from app.outbox import sweep_outbox_once
from tests.conftest import TEST_API_KEY

HEADERS = {"X-API-Key": TEST_API_KEY}


async def _seed_dlq(
    session_factory, *, error: str = "kafka down", offset_sec: int = 0
) -> tuple[uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC)
    inc_id = uuid.uuid4()
    dlq_id = uuid.uuid4()
    async with session_factory() as session:
        session.add(
            Incident(
                id=inc_id,
                source="112",
                source_event_id=f"rep-{inc_id.hex[:8]}",
                channel="112",
                incident_type="flood",
                severity="high",
                original_severity="low",
                title="Replay test",
                description="desc",
                latitude=28.6,
                longitude=77.2,
                geohash="ttnfc00",
                is_recent=True,
                metadata_json={},
                occurred_at=now,
                ingested_at=now,
            )
        )
        session.add(
            IncidentDlq(
                id=dlq_id,
                incident_id=inc_id,
                payload={"id": str(inc_id), "title": "Replay test"},
                attempts=10,
                last_error=error,
                created_at=now - timedelta(minutes=5),
                failed_at=now - timedelta(seconds=offset_sec),
            )
        )
        await session.commit()
    return dlq_id, inc_id


async def test_replay_single_requeues_and_sweeper_publishes(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    pub = s1_app_bundle["publisher"]

    dlq_id, inc_id = await _seed_dlq(sf)
    before_ok = DLQ_REPLAYS_TOTAL.labels(result="ok")._value.get()

    assert (await client.post(f"/api/v1/admin/dlq/{dlq_id}/replay")).status_code == 401
    r = await client.post(f"/api/v1/admin/dlq/{dlq_id}/replay", headers=HEADERS)
    assert r.status_code == 200
    body = r.json()
    assert body["replayed"] is True
    assert body["outcome"] == "requeued"
    assert body["details"]["new_attempts_reset"] is True
    assert DLQ_REPLAYS_TOTAL.labels(result="ok")._value.get() == before_ok + 1

    # Second replay -> 404
    before_nf = DLQ_REPLAYS_TOTAL.labels(result="not_found")._value.get()
    r2 = await client.post(f"/api/v1/admin/dlq/{dlq_id}/replay", headers=HEADERS)
    assert r2.status_code == 404
    assert DLQ_REPLAYS_TOTAL.labels(result="not_found")._value.get() == before_nf + 1

    async with sf() as session:
        assert await session.get(IncidentDlq, dlq_id) is None
        outbox = await session.get(IncidentOutbox, dlq_id)
        assert outbox is not None
        assert outbox.incident_id == inc_id
        assert outbox.attempts == 0
        assert outbox.published_at is None

    stats = await sweep_outbox_once(sf, pub, backoff_seconds=[0.0])
    assert stats["published"] == 1


async def test_replay_conflict_when_outbox_row_exists(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    dlq_id, inc_id = await _seed_dlq(sf)
    async with sf() as session:
        session.add(
            IncidentOutbox(
                id=dlq_id,
                incident_id=inc_id,
                payload={"id": str(inc_id)},
                attempts=0,
            )
        )
        await session.commit()

    before = DLQ_REPLAYS_TOTAL.labels(result="conflict")._value.get()
    r = await client.post(f"/api/v1/admin/dlq/{dlq_id}/replay", headers=HEADERS)
    assert r.status_code == 409
    assert DLQ_REPLAYS_TOTAL.labels(result="conflict")._value.get() == before + 1


async def test_delete_dlq_entry(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    dlq_id, _ = await _seed_dlq(sf)
    before = DLQ_DELETES_TOTAL._value.get()

    assert (await client.delete(f"/api/v1/admin/dlq/{dlq_id}")).status_code == 401
    r = await client.delete(f"/api/v1/admin/dlq/{dlq_id}", headers=HEADERS)
    assert r.status_code == 200
    assert r.json() == {"deleted": True, "entry_id": str(dlq_id)}
    assert DLQ_DELETES_TOTAL._value.get() == before + 1
    assert (await client.delete(f"/api/v1/admin/dlq/{dlq_id}", headers=HEADERS)).status_code == 404


async def test_bulk_replay_and_limit_enforcement(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    await _seed_dlq(sf, error="kafka err", offset_sec=300)
    await _seed_dlq(sf, error="kafka err", offset_sec=100)
    await _seed_dlq(sf, error="nats err", offset_sec=50)

    # Exceeds max_entries -> 422
    over = await client.post(
        "/api/v1/admin/dlq/bulk-replay",
        json={"error_contains": "kafka", "max_entries": 1},
        headers=HEADERS,
    )
    assert over.status_code == 422

    # Auth required
    assert (await client.post("/api/v1/admin/dlq/bulk-replay", json={})).status_code == 401

    ok = await client.post(
        "/api/v1/admin/dlq/bulk-replay",
        json={"error_contains": "kafka", "max_entries": 10},
        headers=HEADERS,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["matched"] == 2
    assert body["replayed"] == 2
    assert body["skipped"] == 0

    rem = await client.get("/api/v1/admin/dlq", headers=HEADERS)
    assert rem.json()["total"] == 1


async def test_concurrent_replay_single_winner(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    dlq_id, _ = await _seed_dlq(sf)

    r1, r2 = await asyncio.gather(
        client.post(f"/api/v1/admin/dlq/{dlq_id}/replay", headers=HEADERS),
        client.post(f"/api/v1/admin/dlq/{dlq_id}/replay", headers=HEADERS),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes[0] == 200
    assert codes[1] in {404, 409}


async def test_single_replay_rate_limit(s1_app_bundle):
    client = s1_app_bundle["client"]
    statuses = []
    for _ in range(11):
        resp = await client.post(f"/api/v1/admin/dlq/{uuid.uuid4()}/replay", headers=HEADERS)
        statuses.append(resp.status_code)
    assert statuses[:10] == [404] * 10
    assert statuses[10] == 429
