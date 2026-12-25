"""Core S8 orchestration: event ingestion, webhook delivery attempts, and DLQ move."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery.dispatcher import dispatch_event_to_subscriptions
from app.delivery.http_client import DeliveryNetworkError, DeliveryTimeout, post_webhook
from app.delivery.signer import sign_body
from app.metrics import (
    DELIVERIES_FAILED_TOTAL,
    DELIVERIES_SUCCEEDED_TOTAL,
    DELIVERIES_TO_DLQ_TOTAL,
    DELIVERY_ATTEMPTS_TOTAL,
    DELIVERY_HTTP_STATUS_TOTAL,
    DELIVERY_LATENCY_SECONDS,
    EVENTS_CONSUMED_TOTAL,
)
from app.models import NotificationDelivery, NotificationDlq, WebhookSubscription

logger = structlog.get_logger(__name__)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def process_event(
    *,
    event_type: str,
    event_id: uuid.UUID,
    payload: dict[str, Any],
    session: AsyncSession,
    bus: str = "unknown",
) -> int:
    """Record consumption metric and route event to all matching enabled subscriptions."""
    EVENTS_CONSUMED_TOTAL.labels(bus=bus, event_type=event_type).inc()
    created = await dispatch_event_to_subscriptions(
        session,
        event_id=event_id,
        event_type=event_type,
        payload=payload,
    )
    logger.info(
        "s8.event.processed",
        bus=bus,
        event_type=event_type,
        event_id=str(event_id),
        deliveries_created=created,
    )
    return created


async def _move_delivery_to_dlq(
    session: AsyncSession,
    delivery: NotificationDelivery,
    now: datetime,
    *,
    attempts: int,
    status_code: int | None,
    response_body: str | None,
    error_text: str | None,
) -> None:
    dlq_row = NotificationDlq(
        id=delivery.id,
        subscription_id=delivery.subscription_id,
        event_id=delivery.event_id,
        event_type=delivery.event_type,
        payload=delivery.payload,
        payload_raw=delivery.payload_raw,
        url=delivery.url,
        status="dlq",
        attempts=attempts,
        last_attempt_at=now,
        last_response_status=status_code,
        last_response_body=response_body,
        last_error=error_text,
        next_retry_at=None,
        delivered_at=None,
        created_at=delivery.created_at,
        moved_to_dlq_at=now,
    )
    session.add(dlq_row)
    await session.execute(
        delete(NotificationDelivery).where(NotificationDelivery.id == delivery.id)
    )
    DELIVERIES_TO_DLQ_TOTAL.labels(event_type=delivery.event_type).inc()
    logger.error(
        "s8.delivery.moved_to_dlq",
        delivery_id=str(delivery.id),
        subscription_id=str(delivery.subscription_id),
        event_type=delivery.event_type,
        attempts=attempts,
        status_code=status_code,
        error=error_text,
    )


async def attempt_delivery(
    *,
    delivery_id: uuid.UUID,
    session: AsyncSession,
    http_client: httpx.AsyncClient,
    max_attempts: int = 10,
    backoff_seconds: list[float] | None = None,
    timeout_seconds: float = 10.0,
) -> str:
    """Attempt one HTTP POST for a pending/failed delivery.

    Returns "delivered", "failed", "dlq", or "skipped".
    """
    delays = (
        backoff_seconds
        if backoff_seconds is not None
        else [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 60.0, 120.0, 300.0]
    )
    delivery = await session.get(NotificationDelivery, delivery_id)
    if delivery is None or delivery.status not in ("pending", "failed"):
        return "skipped"

    sub = await session.get(WebhookSubscription, delivery.subscription_id)
    now = datetime.now(UTC)
    if sub is None:
        delivery.status = "failed"
        delivery.last_attempt_at = now
        delivery.last_error = "subscription deleted"
        delivery.next_retry_at = None
        await session.commit()
        return "skipped"

    raw_bytes = delivery.payload_raw.encode("utf-8")
    signature = sign_body(sub.secret, raw_bytes)
    new_attempts = delivery.attempts + 1
    DELIVERY_ATTEMPTS_TOTAL.labels(event_type=delivery.event_type).inc()

    status_code: int | None = None
    resp_body: str | None = None
    error_text: str | None = None
    succeeded = False

    try:
        status_code, resp_body = await post_webhook(
            http_client,
            url=delivery.url,
            raw_body=raw_bytes,
            signature=signature,
            delivery_id=str(delivery.id),
            timeout_seconds=timeout_seconds,
        )
        DELIVERY_HTTP_STATUS_TOTAL.labels(status_code=str(status_code)).inc()
        if 200 <= status_code < 300:
            succeeded = True
        else:
            error_text = f"HTTP {status_code}"
    except (DeliveryTimeout, DeliveryNetworkError) as exc:
        error_text = str(exc)

    if succeeded:
        delivery.status = "delivered"
        delivery.attempts = new_attempts
        delivery.last_attempt_at = now
        delivery.last_response_status = status_code
        delivery.last_response_body = resp_body
        delivery.last_error = None
        delivery.next_retry_at = None
        delivery.delivered_at = now
        sub.last_delivery_at = now
        sub.last_delivery_status = "delivered"
        await session.commit()

        created_utc = _utc(delivery.created_at) or now
        DELIVERY_LATENCY_SECONDS.observe(max(0.0, (now - created_utc).total_seconds()))
        DELIVERIES_SUCCEEDED_TOTAL.labels(event_type=delivery.event_type).inc()
        logger.info(
            "s8.delivery.succeeded",
            delivery_id=str(delivery.id),
            subscription_id=str(sub.id),
            event_type=delivery.event_type,
            status_code=status_code,
            attempts=new_attempts,
        )
        return "delivered"

    # Failure path
    sub.last_delivery_at = now
    sub.last_delivery_status = "failed"
    if new_attempts >= max_attempts:
        await _move_delivery_to_dlq(
            session,
            delivery,
            now,
            attempts=new_attempts,
            status_code=status_code,
            response_body=resp_body,
            error_text=error_text,
        )
        await session.commit()
        return "dlq"

    delay_idx = min(max(0, new_attempts - 1), len(delays) - 1)
    delay_sec = delays[delay_idx] if delays else 1.0
    delivery.status = "failed"
    delivery.attempts = new_attempts
    delivery.last_attempt_at = now
    delivery.last_response_status = status_code
    delivery.last_response_body = resp_body
    delivery.last_error = error_text
    delivery.next_retry_at = now + timedelta(seconds=delay_sec)
    await session.commit()
    DELIVERIES_FAILED_TOTAL.labels(event_type=delivery.event_type).inc()
    logger.warning(
        "s8.delivery.failed",
        delivery_id=str(delivery.id),
        subscription_id=str(sub.id),
        event_type=delivery.event_type,
        status_code=status_code,
        attempts=new_attempts,
        next_retry_seconds=delay_sec,
        error=error_text,
    )
    return "failed"
