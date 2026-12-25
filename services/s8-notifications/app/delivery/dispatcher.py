"""Route incoming mission.* events to matching webhook subscriptions atomically."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import DELIVERIES_CREATED_TOTAL, DELIVERIES_PENDING_GAUGE
from app.models import NotificationDelivery, WebhookSubscription

logger = structlog.get_logger(__name__)


def serialize_event_payload(payload: dict[str, Any]) -> str:
    """Deterministic compact JSON serialization stored once for byte-exact HMAC retries."""
    return json.dumps(payload, separators=(",", ":"), sort_keys=True, default=str)


def subscription_matches(sub: WebhookSubscription, event_type: str) -> bool:
    if not sub.enabled:
        return False
    types = sub.event_types or []
    return len(types) == 0 or event_type in types


async def dispatch_event_to_subscriptions(
    session: AsyncSession,
    *,
    event_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
) -> int:
    """Create pending delivery rows for every enabled matching subscription.

    Uses SAVEPOINTs per insert so duplicate (subscription_id, event_id, event_type) conflicts
    skip cleanly on both PostgreSQL and SQLite without rolling back valid rows.
    """
    subs = list(
        (
            await session.scalars(
                select(WebhookSubscription)
                .where(WebhookSubscription.enabled.is_(True))
                .order_by(WebhookSubscription.id.asc())
            )
        ).all()
    )
    matching = [s for s in subs if subscription_matches(s, event_type)]
    if not matching:
        return 0

    raw_json = serialize_event_payload(payload)
    now = datetime.now(UTC)
    created = 0

    for sub in matching:
        delivery = NotificationDelivery(
            id=uuid.uuid4(),
            subscription_id=sub.id,
            event_id=event_id,
            event_type=event_type,
            payload=payload,
            payload_raw=raw_json,
            url=sub.url,
            status="pending",
            attempts=0,
            next_retry_at=now,
            created_at=now,
        )
        try:
            async with session.begin_nested():
                session.add(delivery)
                await session.flush()
            created += 1
        except IntegrityError:
            logger.debug(
                "s8.delivery.duplicate_skipped",
                subscription_id=str(sub.id),
                event_id=str(event_id),
                event_type=event_type,
            )

    await session.commit()
    if created:
        DELIVERIES_CREATED_TOTAL.labels(event_type=event_type).inc(created)
        DELIVERIES_PENDING_GAUGE.inc(created)
    return created
