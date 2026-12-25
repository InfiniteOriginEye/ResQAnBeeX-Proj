"""Tests for S9 DLQ admin endpoints (list, filters, inspect, auth, payload preview)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers import CompositeConsumer, NullConsumer
from app.db import Base
from app.main import create_app
from app.models import TriageDlq
from app.publishers import CompositePublisher, NullPublisher

TEST_KEY = "test-s9-key"
HEADERS = {"X-API-Key": TEST_KEY}


@pytest.fixture
async def s9_dlq_bundle(tmp_path, rules_path):
    db_file = tmp_path / "s9_dlq.db"
    settings = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S9_TRIAGE_RULES_PATH=str(rules_path),
        S9_API_KEY=TEST_KEY,
        S9_EVENT_BUS_MODE="null",
        S9_OUTBOX_ENABLED=False,
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([NullPublisher()]),
        consumer_override=CompositeConsumer([NullConsumer()]),
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield {"client": client, "sf": app.state.session_factory}


async def _seed(sf, *, err="kafka timeout", offset_sec=0, payload=None) -> uuid.UUID:
    now = datetime.now(UTC)
    did = uuid.uuid4()
    inc_id = uuid.uuid4()
    async with sf() as s:
        s.add(
            TriageDlq(
                id=did,
                incident_id=inc_id,
                payload=payload or {"id": str(uuid.uuid4()), "incident_id": str(inc_id)},
                attempts=10,
                last_error=err,
                created_at=now - timedelta(minutes=10),
                failed_at=now - timedelta(seconds=offset_sec),
            )
        )
        await s.commit()
    return did


async def test_s9_dlq_auth_and_list_filters(s9_dlq_bundle):
    c, sf = s9_dlq_bundle["client"], s9_dlq_bundle["sf"]
    assert (await c.get("/api/v1/admin/dlq")).status_code == 401
    assert (await c.get("/api/v1/admin/dlq", headers={"X-API-Key": "wrong"})).status_code == 401

    id_old = await _seed(sf, err="nats refused", offset_sec=500)
    id_new = await _seed(sf, err="Kafka down", offset_sec=30)

    r = await c.get("/api/v1/admin/dlq?limit=1", headers=HEADERS)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert body["summary"] == {"outbox_count": 2, "consumer_count": 0}
    assert body["items"][0]["id"] == str(id_new)

    p2 = await c.get("/api/v1/admin/dlq?limit=1&offset=1", headers=HEADERS)
    assert p2.json()["items"][0]["id"] == str(id_old)

    flt = await c.get("/api/v1/admin/dlq?error_contains=kafka", headers=HEADERS)
    assert flt.json()["total"] == 1

    cons = await c.get("/api/v1/admin/dlq?dlq_type=consumer", headers=HEADERS)
    assert cons.json()["items"] == []


async def test_s9_dlq_inspect_limits(s9_dlq_bundle):
    c, sf = s9_dlq_bundle["client"], s9_dlq_bundle["sf"]
    assert (await c.get(f"/api/v1/admin/dlq/{uuid.uuid4()}", headers=HEADERS)).status_code == 404

    mid = await _seed(sf, payload={"blob": "a" * 3000})
    r1 = await c.get(f"/api/v1/admin/dlq/{mid}", headers=HEADERS)
    assert len(r1.json()["payload_preview"]) == 2000
    r2 = await c.get(f"/api/v1/admin/dlq/{mid}?include_payload=true", headers=HEADERS)
    assert len(r2.json()["payload_preview"]) > 3000

    big = await _seed(sf, payload={"blob": "b" * 21000})
    r3 = await c.get(f"/api/v1/admin/dlq/{big}?include_payload=true", headers=HEADERS)
    assert r3.status_code == 200
    assert r3.json()["payload_preview"] is None
    assert "20000" in r3.json()["error"]
