"""Tests for /health §4.5 JSON schema and ok vs degraded states."""

import uuid
from datetime import UTC, datetime, timedelta

from app.models import Incident, IncidentDlq, IncidentOutbox


async def _seed_incident(sf) -> uuid.UUID:
    inc_id = uuid.uuid4()
    async with sf() as session:
        session.add(
            Incident(
                id=inc_id,
                source="health_test",
                source_event_id=f"HLTH-{inc_id.hex[:6]}",
                channel="112",
                incident_type="flood",
                severity="high",
                original_severity="low",
                title="Health seed",
                description="",
                latitude=11.5,
                longitude=76.1,
                geohash="tdn1t68",
                is_recent=True,
                metadata_json={},
                occurred_at=datetime.now(UTC) - timedelta(minutes=5),
                ingested_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return inc_id


async def test_health_ok_when_clean(s1_app_bundle):
    client = s1_app_bundle["client"]
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "status": "ok",
        "db": "ok",
        "event_bus_mode": "both",
        "outbox": {"pending": 0, "oldest_pending_seconds": None},
        "dlq": {"recent": 0, "total": 0},
        "buses": {"nats": "ok", "kafka": "ok"},
    }


async def test_health_degraded_on_stale_outbox(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    inc_id = await _seed_incident(sf)

    async with sf() as session:
        session.add(
            IncidentOutbox(
                id=uuid.uuid4(),
                incident_id=inc_id,
                payload={"id": str(inc_id)},
                attempts=2,
                created_at=datetime.now(UTC) - timedelta(seconds=120),
            )
        )
        await session.commit()

    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["outbox"]["pending"] == 1
    assert body["outbox"]["oldest_pending_seconds"] >= 60


async def test_health_degraded_on_recent_dlq(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    inc_id = await _seed_incident(sf)

    async with sf() as session:
        session.add(
            IncidentDlq(
                id=uuid.uuid4(),
                incident_id=inc_id,
                payload={"id": str(inc_id)},
                attempts=10,
                last_error="kafka down",
                created_at=datetime.now(UTC) - timedelta(minutes=10),
                failed_at=datetime.now(UTC) - timedelta(seconds=60),
            )
        )
        await session.commit()

    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dlq"]["recent"] == 1
    assert body["dlq"]["total"] == 1
