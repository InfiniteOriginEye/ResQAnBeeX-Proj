"""Tests for S6 DLQ admin endpoints (list, filters, inspect, auth, payload preview)."""

import uuid
from datetime import UTC, datetime, timedelta

from app.models import IntegrationDlq

HEADERS = {"X-API-Key": "dev-key-change-me"}


async def _seed(sf, *, err="kafka timeout", offset_sec=0, payload=None) -> uuid.UUID:
    now = datetime.now(UTC)
    did = uuid.uuid4()
    inc_id = uuid.uuid4()
    async with sf() as s:
        s.add(
            IntegrationDlq(
                id=did,
                dispatch_decision_id=uuid.uuid4(),
                incident_id=inc_id,
                topic="dispatch.ready",
                payload=payload or {"id": str(uuid.uuid4()), "incident_id": str(inc_id)},
                attempts=10,
                last_error=err,
                created_at=now - timedelta(minutes=10),
                failed_at=now - timedelta(seconds=offset_sec),
            )
        )
        await s.commit()
    return did


async def test_s6_dlq_auth_list_and_inspect(api_client):
    sf = api_client._transport.app.state.session_factory
    assert (await api_client.get("/api/v1/admin/dlq")).status_code == 401
    assert (
        await api_client.get("/api/v1/admin/dlq", headers={"X-API-Key": "bad"})
    ).status_code == 401

    id_old = await _seed(sf, err="nats error", offset_sec=400)
    id_new = await _seed(sf, err="Kafka down", offset_sec=30)

    r = await api_client.get("/api/v1/admin/dlq?limit=1", headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["total"] == 2
    assert r.json()["items"][0]["id"] == str(id_new)
    assert r.json()["items"][0]["topic"] == "dispatch.ready"

    p2 = await api_client.get("/api/v1/admin/dlq?limit=1&offset=1", headers=HEADERS)
    assert p2.json()["items"][0]["id"] == str(id_old)

    flt = await api_client.get("/api/v1/admin/dlq?error_contains=kafka", headers=HEADERS)
    assert flt.json()["total"] == 1

    mid = await _seed(sf, payload={"blob": "a" * 3000})
    assert (
        len(
            (await api_client.get(f"/api/v1/admin/dlq/{mid}", headers=HEADERS)).json()[
                "payload_preview"
            ]
        )
        == 2000
    )
    big = await _seed(sf, payload={"blob": "b" * 21000})
    rb = await api_client.get(f"/api/v1/admin/dlq/{big}?include_payload=true", headers=HEADERS)
    assert (
        rb.status_code == 200
        and rb.json()["payload_preview"] is None
        and "20000" in rb.json()["error"]
    )
