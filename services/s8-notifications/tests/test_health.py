"""Tests for S8 /health endpoint status and degradation rules."""

import uuid
from datetime import UTC, datetime

from app.models import NotificationDlq, WebhookSubscription


async def test_health_ok_and_degraded_on_recent_failure_or_dlq(api_bundle):
    c = api_bundle["client"]
    sf = api_bundle["sf"]

    r = await c.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["consumers"] == {"kafka": "running", "nats": "running"}

    now = datetime.now(UTC)
    async with sf() as s:
        s.add(
            WebhookSubscription(
                id=uuid.uuid4(),
                name="failing",
                url="http://fail/hook",
                secret="sec",
                event_types=[],
                enabled=True,
                last_delivery_at=now,
                last_delivery_status="failed",
            )
        )
        s.add(
            NotificationDlq(
                id=uuid.uuid4(),
                subscription_id=uuid.uuid4(),
                event_id=uuid.uuid4(),
                event_type="mission.assigned",
                payload={},
                payload_raw="{}",
                url="http://fail/hook",
                status="dlq",
                attempts=10,
                last_error="HTTP 500",
                created_at=now,
                moved_to_dlq_at=now,
            )
        )
        await s.commit()

    r2 = await c.get("/health")
    assert r2.status_code == 200
    assert r2.json()["status"] == "degraded"
    assert r2.json()["dlq"]["recent"] == 1
