"""In-process E2E test: subscribe -> process mission event -> sweep -> verify HMAC signature."""

import uuid

from app.delivery.signer import verify_signature
from app.delivery.sweeper import sweep_deliveries_once
from app.service import process_event
from tests.conftest import AUTH_HEADERS, make_mission_payload


async def test_local_e2e_subscribe_deliver_verify_hmac(api_bundle):
    c = api_bundle["client"]
    sf = api_bundle["sf"]
    http = api_bundle["http"]
    received = api_bundle["received"]

    sub_resp = await c.post(
        "/api/v1/subscriptions",
        json={
            "name": "Local E2E",
            "url": "http://receiver.local/webhook",
            "secret": "shared-e2e-secret",
            "event_types": ["mission.assigned", "mission.completed"],
        },
        headers=AUTH_HEADERS,
    )
    assert sub_resp.status_code == 201

    mid = uuid.uuid4()
    async with sf() as s:
        created = await process_event(
            event_type="mission.assigned",
            event_id=mid,
            payload=make_mission_payload(mid),
            session=s,
            bus="kafka",
        )
        # Filtered out event creates 0 deliveries
        filtered = await process_event(
            event_type="mission.aborted",
            event_id=mid,
            payload=make_mission_payload(mid, status="aborted"),
            session=s,
            bus="kafka",
        )
    assert created == 1 and filtered == 0

    stats = await sweep_deliveries_once(sf, http, max_attempts=3, backoff_seconds=[1.0, 2.0])
    assert stats["delivered"] == 1
    assert len(received) == 1

    req = received[0]
    assert req.headers["X-ResQ-Delivery-ID"]
    assert verify_signature("shared-e2e-secret", req.content, req.headers["X-ResQ-Signature"])

    delivs = await c.get(f"/api/v1/deliveries?event_id={mid}")
    assert delivs.status_code == 200
    assert delivs.json()["total"] == 1
    assert delivs.json()["items"][0]["status"] == "delivered"
