"""Tests for S8 deliveries API (list, filters, summary, inspect, retry, DLQ admin)."""

import uuid
from datetime import UTC, datetime

from app.models import NotificationDelivery, NotificationDlq
from tests.conftest import AUTH_HEADERS, make_mission_payload


async def test_deliveries_list_retry_and_dlq_admin(api_bundle):
    c = api_bundle["client"]
    sf = api_bundle["sf"]
    sub_id = uuid.uuid4()
    now = datetime.now(UTC)
    d_pend = uuid.uuid4()
    d_fail = uuid.uuid4()
    d_done = uuid.uuid4()
    d_dlq = uuid.uuid4()

    async with sf() as s:
        for did, st, ev_type in (
            (d_pend, "pending", "mission.assigned"),
            (d_fail, "failed", "mission.started"),
            (d_done, "delivered", "mission.completed"),
        ):
            s.add(
                NotificationDelivery(
                    id=did,
                    subscription_id=sub_id,
                    event_id=uuid.uuid4(),
                    event_type=ev_type,
                    payload=make_mission_payload(),
                    payload_raw='{"ok":true}',
                    url="http://x/hook",
                    status=st,
                    delivered_at=now if st == "delivered" else None,
                    created_at=now,
                )
            )
        s.add(
            NotificationDlq(
                id=d_dlq,
                subscription_id=sub_id,
                event_id=uuid.uuid4(),
                event_type="mission.aborted",
                payload=make_mission_payload(),
                payload_raw='{"ok":true}',
                url="http://x/hook",
                status="dlq",
                attempts=10,
                last_error="HTTP 500",
                created_at=now,
                moved_to_dlq_at=now,
            )
        )
        await s.commit()

    r = await c.get("/api/v1/deliveries")
    assert r.status_code == 200
    assert r.json()["summary"] == {"pending": 1, "delivered": 1, "failed": 1, "dlq": 1}

    assert (await c.get("/api/v1/deliveries?status=dlq")).json()["total"] == 1
    assert (await c.get(f"/api/v1/deliveries/{d_fail}")).status_code == 200
    assert (await c.get(f"/api/v1/deliveries/{uuid.uuid4()}")).status_code == 404

    assert (await c.post(f"/api/v1/deliveries/{d_fail}/retry")).status_code == 401
    assert (
        await c.post(f"/api/v1/deliveries/{d_done}/retry", headers=AUTH_HEADERS)
    ).status_code == 409
    assert (
        await c.post(f"/api/v1/deliveries/{d_pend}/retry", headers=AUTH_HEADERS)
    ).status_code == 409
    rf = await c.post(f"/api/v1/deliveries/{d_fail}/retry", headers=AUTH_HEADERS)
    assert rf.status_code == 200 and rf.json()["queued_for_retry"] is True

    # DLQ admin list + replay moves back to deliveries
    dlq_list = await c.get("/api/v1/admin/dlq", headers=AUTH_HEADERS)
    assert dlq_list.status_code == 200 and dlq_list.json()["total"] == 1
    rep = await c.post(f"/api/v1/admin/dlq/{d_dlq}/replay", headers=AUTH_HEADERS)
    assert rep.status_code == 200 and rep.json()["outcome"] == "requeued"
    assert (await c.get("/api/v1/admin/dlq", headers=AUTH_HEADERS)).json()["total"] == 0
