"""Tests for S1 DLQ admin list, inspect, filter, pagination, auth, and payload preview."""

import uuid
from datetime import UTC, datetime, timedelta

from app.models import Incident, IncidentDlq
from tests.conftest import TEST_API_KEY

HEADERS = {"X-API-Key": TEST_API_KEY}


async def _seed_incident_and_dlq(
    session_factory,
    *,
    last_error: str = "kafka timeout",
    failed_offset_sec: int = 0,
    payload_override: dict | None = None,
) -> uuid.UUID:
    now = datetime.now(UTC)
    inc_id = uuid.uuid4()
    dlq_id = uuid.uuid4()
    async with session_factory() as session:
        inc = Incident(
            id=inc_id,
            source="112",
            source_event_id=f"ev-{inc_id.hex[:8]}",
            channel="112",
            incident_type="flood",
            severity="high",
            original_severity="low",
            title="Test",
            description="desc",
            latitude=28.6,
            longitude=77.2,
            geohash="ttnfc00",
            is_recent=True,
            metadata_json={},
            occurred_at=now,
            ingested_at=now,
        )
        dlq = IncidentDlq(
            id=dlq_id,
            incident_id=inc_id,
            payload=payload_override or {"id": str(inc_id), "title": "Test"},
            attempts=10,
            last_error=last_error,
            created_at=now - timedelta(minutes=10),
            failed_at=now - timedelta(seconds=failed_offset_sec),
        )
        session.add_all([inc, dlq])
        await session.commit()
    return dlq_id


async def test_dlq_list_auth_required(s1_app_bundle):
    client = s1_app_bundle["client"]
    assert (await client.get("/api/v1/admin/dlq")).status_code == 401
    assert (await client.get("/api/v1/admin/dlq", headers={"X-API-Key": "bad"})).status_code == 401


async def test_dlq_list_filters_pagination_and_summary(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]

    id_old = await _seed_incident_and_dlq(sf, last_error="NATS refused", failed_offset_sec=600)
    id_mid = await _seed_incident_and_dlq(sf, last_error="Kafka timeout", failed_offset_sec=300)
    id_new = await _seed_incident_and_dlq(sf, last_error="kafka broker down", failed_offset_sec=60)

    resp = await client.get("/api/v1/admin/dlq?limit=2&offset=0", headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert body["summary"] == {"outbox_count": 3, "consumer_count": 0}
    assert [i["id"] for i in body["items"]] == [str(id_new), str(id_mid)]
    assert all(i["dlq_type"] == "outbox" for i in body["items"])

    page2 = await client.get("/api/v1/admin/dlq?limit=2&offset=2", headers=HEADERS)
    assert [i["id"] for i in page2.json()["items"]] == [str(id_old)]

    # case-insensitive error_contains
    flt = await client.get("/api/v1/admin/dlq?error_contains=KAFKA", headers=HEADERS)
    assert flt.json()["total"] == 2

    # since/until filters
    since = (datetime.now(UTC) - timedelta(seconds=400)).isoformat()
    sr = await client.get("/api/v1/admin/dlq", params={"since": since}, headers=HEADERS)
    assert sr.json()["total"] == 2

    until = (datetime.now(UTC) - timedelta(seconds=400)).isoformat()
    ur = await client.get("/api/v1/admin/dlq", params={"until": until}, headers=HEADERS)
    assert ur.json()["total"] == 1

    # consumer filter returns empty list cleanly
    cr = await client.get("/api/v1/admin/dlq?dlq_type=consumer", headers=HEADERS)
    assert cr.status_code == 200
    assert cr.json()["items"] == []
    assert cr.json()["total"] == 0


async def test_dlq_inspect_preview_and_limits(s1_app_bundle):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]

    r_nf = await client.get(f"/api/v1/admin/dlq/{uuid.uuid4()}", headers=HEADERS)
    assert r_nf.status_code == 404
    assert (await client.get(f"/api/v1/admin/dlq/{uuid.uuid4()}")).status_code == 401

    medium_id = await _seed_incident_and_dlq(sf, payload_override={"blob": "a" * 3000})
    r1 = await client.get(f"/api/v1/admin/dlq/{medium_id}", headers=HEADERS)
    assert r1.status_code == 200
    assert len(r1.json()["payload_preview"]) == 2000

    r2 = await client.get(f"/api/v1/admin/dlq/{medium_id}?include_payload=true", headers=HEADERS)
    assert r2.status_code == 200
    assert len(r2.json()["payload_preview"]) > 3000
    assert r2.json()["error"] is None

    huge_id = await _seed_incident_and_dlq(sf, payload_override={"blob": "x" * 21000})
    r3 = await client.get(f"/api/v1/admin/dlq/{huge_id}?include_payload=true", headers=HEADERS)
    assert r3.status_code == 200
    assert r3.json()["payload_preview"] is None
    assert "20000" in r3.json()["error"]
