"""Tests for S8 delivery idempotency (same mission across lifecycle events vs redelivery)."""

import uuid

from sqlalchemy import func, select

from app.delivery.dispatcher import dispatch_event_to_subscriptions
from app.models import NotificationDelivery, WebhookSubscription
from tests.conftest import make_mission_payload


async def test_same_mission_different_event_types_both_deliver(db_session_factory):
    _, sf = db_session_factory
    async with sf() as s:
        sub = WebhookSubscription(
            id=uuid.uuid4(),
            name="ops",
            url="http://ops/hook",
            secret="sec",
            event_types=[],
            enabled=True,
        )
        sub2 = WebhookSubscription(
            id=uuid.uuid4(),
            name="ops2",
            url="http://ops2/hook",
            secret="sec2",
            event_types=[],
            enabled=True,
        )
        s.add_all([sub, sub2])
        await s.commit()

    mission_id = uuid.uuid4()
    payload = make_mission_payload(mission_id)
    async with sf() as s:
        c1 = await dispatch_event_to_subscriptions(
            s, event_id=mission_id, event_type="mission.assigned", payload=payload
        )
        c2 = await dispatch_event_to_subscriptions(
            s, event_id=mission_id, event_type="mission.started", payload=payload
        )
        c3 = await dispatch_event_to_subscriptions(
            s, event_id=mission_id, event_type="mission.completed", payload=payload
        )
        # Redelivery of exact same (sub, mission_id, mission.assigned) is skipped
        c_dup = await dispatch_event_to_subscriptions(
            s, event_id=mission_id, event_type="mission.assigned", payload=payload
        )
        total = await s.scalar(select(func.count(NotificationDelivery.id)))

    assert (c1, c2, c3, c_dup) == (2, 2, 2, 0)
    assert total == 6
