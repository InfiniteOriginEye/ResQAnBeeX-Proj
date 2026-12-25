"""Tests for delivery sweeper (FIFO, next_retry_at gating, batch size, concurrency)."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select

from app.delivery.sweeper import sweep_deliveries_once
from app.models import NotificationDelivery, WebhookSubscription
from tests.conftest import make_mission_payload, make_mock_client


async def test_sweeper_batch_and_future_retry_gating(db_session_factory):
    _, sf = db_session_factory
    sub_id = uuid.uuid4()
    now = datetime.now(UTC)
    async with sf() as s:
        s.add(
            WebhookSubscription(
                id=sub_id, name="h", url="http://h/w", secret="s", event_types=[], enabled=True
            )
        )
        # 5 ready deliveries
        for i in range(5):
            s.add(
                NotificationDelivery(
                    id=uuid.uuid4(),
                    subscription_id=sub_id,
                    event_id=uuid.uuid4(),
                    event_type="mission.assigned",
                    payload=make_mission_payload(),
                    payload_raw='{"ok":true}',
                    url="http://h/w",
                    status="pending",
                    attempts=0,
                    next_retry_at=now - timedelta(seconds=10),
                    created_at=now - timedelta(seconds=60 - i),
                )
            )
        # 1 failed delivery whose next_retry_at is in the future
        s.add(
            NotificationDelivery(
                id=uuid.uuid4(),
                subscription_id=sub_id,
                event_id=uuid.uuid4(),
                event_type="mission.assigned",
                payload=make_mission_payload(),
                payload_raw='{"ok":true}',
                url="http://h/w",
                status="failed",
                attempts=1,
                next_retry_at=now + timedelta(minutes=10),
                created_at=now - timedelta(seconds=100),
            )
        )
        await s.commit()

    async with make_mock_client(lambda _r: httpx.Response(200, text="ok")) as hc:
        s1 = await sweep_deliveries_once(sf, hc, batch_size=3, max_concurrent=2)
        s2 = await sweep_deliveries_once(sf, hc, batch_size=10, max_concurrent=2)

    assert s1["delivered"] == 3
    assert s2["delivered"] == 2  # future failed row untouched
    async with sf() as s:
        still_failed = await s.scalar(
            select(func.count(NotificationDelivery.id)).where(
                NotificationDelivery.status == "failed"
            )
        )
    assert still_failed == 1
