"""Tests for event -> subscription routing and duplicate handling."""

import uuid

from sqlalchemy import select

from app.delivery.dispatcher import dispatch_event_to_subscriptions
from app.metrics import DELIVERIES_CREATED_TOTAL
from app.models import NotificationDelivery, WebhookSubscription
from tests.conftest import make_mission_payload


async def test_dispatcher_routing_and_empty_filter(db_session_factory):
    _, sf = db_session_factory
    async with sf() as s:
        s1 = WebhookSubscription(
            id=uuid.uuid4(),
            name="exact",
            url="http://a/hook",
            secret="s1",
            event_types=["mission.assigned"],
            enabled=True,
        )
        s2 = WebhookSubscription(
            id=uuid.uuid4(),
            name="all",
            url="http://b/hook",
            secret="s2",
            event_types=[],
            enabled=True,
        )
        s3 = WebhookSubscription(
            id=uuid.uuid4(),
            name="disabled",
            url="http://c/hook",
            secret="s3",
            event_types=["mission.assigned"],
            enabled=False,
        )
        s4 = WebhookSubscription(
            id=uuid.uuid4(),
            name="other",
            url="http://d/hook",
            secret="s4",
            event_types=["mission.aborted"],
            enabled=True,
        )
        s.add_all([s1, s2, s3, s4])
        await s.commit()

    mid = uuid.uuid4()
    payload = make_mission_payload(mid)
    before = DELIVERIES_CREATED_TOTAL.labels(event_type="mission.assigned")._value.get()
    async with sf() as s:
        created = await dispatch_event_to_subscriptions(
            s, event_id=mid, event_type="mission.assigned", payload=payload
        )
    assert created == 2
    assert DELIVERIES_CREATED_TOTAL.labels(event_type="mission.assigned")._value.get() == before + 2

    # Duplicate delivery skipped
    async with sf() as s:
        dup = await dispatch_event_to_subscriptions(
            s, event_id=mid, event_type="mission.assigned", payload=payload
        )
    assert dup == 0

    # Unknown event type caught only by empty-list sub
    async with sf() as s:
        unk = await dispatch_event_to_subscriptions(
            s, event_id=uuid.uuid4(), event_type="unknown.type", payload=payload
        )
    assert unk == 1

    async with sf() as s:
        rows = list((await s.scalars(select(NotificationDelivery))).all())
    assert len(rows) == 3
