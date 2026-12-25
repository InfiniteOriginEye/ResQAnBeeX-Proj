"""Tests for S9 DLQ replay, delete, bulk replay, concurrency, metrics, and rate limiting."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers import CompositeConsumer, NullConsumer
from app.db import Base
from app.main import create_app
from app.metrics import DLQ_DELETES_TOTAL, DLQ_REPLAYS_TOTAL
from app.models import TriageDlq, TriageOutbox
from app.outbox import sweep_outbox_once
from app.publishers import CompositePublisher
from tests.conftest import FakeKafkaPublisher, FakeNatsPublisher

TEST_KEY = "test-s9-key"
HEADERS = {"X-API-Key": TEST_KEY}


@pytest.fixture
async def s9_replay_bundle(tmp_path, rules_path):
    db_file = tmp_path / "s9_replay.db"
    settings = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S9_TRIAGE_RULES_PATH=str(rules_path),
        S9_API_KEY=TEST_KEY,
        S9_EVENT_BUS_MODE="both",
        S9_OUTBOX_ENABLED=False,
    )
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    app = create_app(
        settings_override=settings,
        publisher_override=pub,
        consumer_override=CompositeConsumer([NullConsumer()]),
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield {"client": client, "sf": app.state.session_factory, "pub": pub}


async def _seed(sf, *, err="kafka err", offset_sec=0) -> tuple[uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC)
    did, inc_id = uuid.uuid4(), uuid.uuid4()
    async with sf() as s:
        s.add(
            TriageDlq(
                id=did,
                incident_id=inc_id,
                payload={"id": str(uuid.uuid4()), "incident_id": str(inc_id)},
                attempts=10,
                last_error=err,
                created_at=now - timedelta(minutes=5),
                failed_at=now - timedelta(seconds=offset_sec),
            )
        )
        await s.commit()
    return did, inc_id


async def test_s9_replay_and_sweeper(s9_replay_bundle):
    c, sf, pub = s9_replay_bundle["client"], s9_replay_bundle["sf"], s9_replay_bundle["pub"]
    did, inc_id = await _seed(sf)
    before = DLQ_REPLAYS_TOTAL.labels(result="ok")._value.get()

    assert (await c.post(f"/api/v1/admin/dlq/{did}/replay")).status_code == 401
    r = await c.post(f"/api/v1/admin/dlq/{did}/replay", headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["outcome"] == "requeued"
    assert DLQ_REPLAYS_TOTAL.labels(result="ok")._value.get() == before + 1
    assert (await c.post(f"/api/v1/admin/dlq/{did}/replay", headers=HEADERS)).status_code == 404

    async with sf() as s:
        outbox = await s.get(TriageOutbox, did)
        assert outbox is not None and outbox.incident_id == inc_id and outbox.attempts == 0

    stats = await sweep_outbox_once(sf, pub, backoff_seconds=[0.0])
    assert stats["published"] == 1


async def test_s9_replay_conflict_and_delete(s9_replay_bundle):
    c, sf = s9_replay_bundle["client"], s9_replay_bundle["sf"]
    did, inc_id = await _seed(sf)
    async with sf() as s:
        s.add(TriageOutbox(id=did, incident_id=inc_id, payload={"incident_id": str(inc_id)}))
        await s.commit()
    assert (await c.post(f"/api/v1/admin/dlq/{did}/replay", headers=HEADERS)).status_code == 409

    did2, _ = await _seed(sf)
    before = DLQ_DELETES_TOTAL._value.get()
    r = await c.delete(f"/api/v1/admin/dlq/{did2}", headers=HEADERS)
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert DLQ_DELETES_TOTAL._value.get() == before + 1


async def test_s9_bulk_replay_and_concurrency_and_ratelimit(s9_replay_bundle):
    c, sf = s9_replay_bundle["client"], s9_replay_bundle["sf"]
    await _seed(sf, err="kafka a", offset_sec=300)
    await _seed(sf, err="kafka b", offset_sec=100)
    await _seed(sf, err="nats c", offset_sec=50)

    over = await c.post(
        "/api/v1/admin/dlq/bulk-replay",
        json={"error_contains": "kafka", "max_entries": 1},
        headers=HEADERS,
    )
    assert over.status_code == 422

    ok = await c.post(
        "/api/v1/admin/dlq/bulk-replay",
        json={"error_contains": "kafka", "max_entries": 5},
        headers=HEADERS,
    )
    assert ok.status_code == 200
    assert ok.json()["replayed"] == 2

    race_id, _ = await _seed(sf)
    r1, r2 = await asyncio.gather(
        c.post(f"/api/v1/admin/dlq/{race_id}/replay", headers=HEADERS),
        c.post(f"/api/v1/admin/dlq/{race_id}/replay", headers=HEADERS),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes[0] == 200 and codes[1] in {404, 409}

    # Bulk rate limit: 2 already used above; 3rd succeeds, 4th -> 429
    r3 = await c.post("/api/v1/admin/dlq/bulk-replay", json={"max_entries": 5}, headers=HEADERS)
    r4 = await c.post("/api/v1/admin/dlq/bulk-replay", json={"max_entries": 5}, headers=HEADERS)
    assert r3.status_code == 200
    assert r4.status_code == 429
