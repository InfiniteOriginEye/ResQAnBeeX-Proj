"""Tests for process_event and attempt_delivery (success, retry backoff, DLQ move)."""

import uuid

import httpx

from app.delivery.signer import verify_signature
from app.models import NotificationDelivery, NotificationDlq, WebhookSubscription
from app.service import attempt_delivery, process_event
from tests.conftest import make_mission_payload, make_mock_client


async def test_attempt_delivery_success_retry_and_dlq(db_session_factory):
    _, sf = db_session_factory
    sub_id = uuid.uuid4()
    async with sf() as s:
        s.add(
            WebhookSubscription(
                id=sub_id,
                name="hook",
                url="http://target/hook",
                secret="my-secret",
                event_types=[],
                enabled=True,
            )
        )
        await s.commit()

    mid = uuid.uuid4()
    async with sf() as s:
        created = await process_event(
            event_type="mission.assigned",
            event_id=mid,
            payload=make_mission_payload(mid),
            session=s,
            bus="kafka",
        )
    assert created == 1

    # Success path verifies HMAC signature
    captured = {}

    def ok_handler(req: httpx.Request) -> httpx.Response:
        captured["sig"] = req.headers["X-ResQ-Signature"]
        captured["body"] = req.content
        return httpx.Response(200, text="accepted")

    async with sf() as s:
        from sqlalchemy import select

        d = await s.scalar(select(NotificationDelivery))
        async with make_mock_client(ok_handler) as hc:
            res = await attempt_delivery(delivery_id=d.id, session=s, http_client=hc)
    assert res == "delivered"
    assert verify_signature("my-secret", captured["body"], captured["sig"])

    # Failure -> retry -> DLQ after max_attempts=2
    mid2 = uuid.uuid4()
    async with sf() as s:
        await process_event(
            event_type="mission.aborted",
            event_id=mid2,
            payload=make_mission_payload(mid2),
            session=s,
            bus="nats",
        )
        from sqlalchemy import select

        d2 = await s.scalar(
            select(NotificationDelivery).where(NotificationDelivery.event_id == mid2)
        )
        d2_id = d2.id

    def fail_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    async with make_mock_client(fail_handler) as hc:
        async with sf() as s:
            r1 = await attempt_delivery(
                delivery_id=d2_id, session=s, http_client=hc, max_attempts=2, backoff_seconds=[1.0]
            )
        async with sf() as s:
            r2 = await attempt_delivery(
                delivery_id=d2_id, session=s, http_client=hc, max_attempts=2, backoff_seconds=[1.0]
            )
    assert r1 == "failed"
    assert r2 == "dlq"
    async with sf() as s:
        assert await s.get(NotificationDelivery, d2_id) is None
        assert await s.get(NotificationDlq, d2_id) is not None
