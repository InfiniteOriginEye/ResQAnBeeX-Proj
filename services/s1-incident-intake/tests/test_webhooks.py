"""Tests for POST /webhooks/erss HMAC-SHA256 verification, 503 misconfig, and idempotency."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import Incident, IncidentOutbox
from app.rate_limit import limiter
from tests.conftest import TEST_API_KEY, TEST_WEBHOOK_SECRET


def _sign(body: bytes, secret: str = TEST_WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _webhook_bytes(event_id: str) -> bytes:
    payload = {
        "source_event_id": event_id,
        "incident_type": "flood",
        "severity": "low",
        "title": "112 webhook flood report",
        "description": "Caller trapped on rooftop",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
    }
    return json.dumps(payload).encode("utf-8")


async def test_webhook_valid_hmac_creates_and_enriches(s1_app_bundle):
    client = s1_app_bundle["client"]
    raw = _webhook_bytes("WH-VALID-1")
    sig = _sign(raw)

    resp = await client.post(
        "/webhooks/erss",
        content=raw,
        headers={"Content-Type": "application/json", "X-ERSS-Signature": sig},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["source"] == "112_ERSS"
    assert body["channel"] == "112"
    assert body["severity"] == "high"


async def test_webhook_missing_hmac_returns_401(s1_app_bundle):
    client = s1_app_bundle["client"]
    raw = _webhook_bytes("WH-MISSING")
    resp = await client.post(
        "/webhooks/erss",
        content=raw,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 401


async def test_webhook_invalid_hmac_returns_401_and_no_db_write(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    raw = _webhook_bytes("WH-BAD")
    resp = await client.post(
        "/webhooks/erss",
        content=raw,
        headers={"Content-Type": "application/json", "X-ERSS-Signature": "deadbeef"},
    )
    assert resp.status_code == 401
    async with sf() as session:
        assert (await session.scalar(select(func.count(Incident.id)))) == 0
        assert (await session.scalar(select(func.count(IncidentOutbox.id)))) == 0


async def test_webhook_duplicate_returns_409(s1_app_bundle):
    client = s1_app_bundle["client"]
    raw = _webhook_bytes("WH-DUP-1")
    sig = _sign(raw)
    headers = {"Content-Type": "application/json", "X-ERSS-Signature": sig}

    first = await client.post("/webhooks/erss", content=raw, headers=headers)
    second = await client.post("/webhooks/erss", content=raw, headers=headers)
    assert first.status_code == 201
    assert second.status_code == 409


async def test_webhook_unset_secret_returns_503(tmp_path: Path, rules_path: Path):
    db_file = tmp_path / "test_wh_503.db"
    settings = Settings(
        S1_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S1_API_KEY=TEST_API_KEY,
        S1_ERSS_WEBHOOK_SECRET="",
        S1_ENRICHMENT_RULES_PATH=str(rules_path),
        S1_OUTBOX_ENABLED=False,
        EVENT_BUS_MODE="null",
    )
    limiter.reset()
    app = create_app(settings_override=settings, start_sweeper=False)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            resp = await client.post(
                "/webhooks/erss",
                content=_webhook_bytes("WH-503"),
                headers={"Content-Type": "application/json"},
            )
            assert resp.status_code == 503
