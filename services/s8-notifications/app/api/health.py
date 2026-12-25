"""Health endpoint for S8 Notification Service with delivery/DLQ/sweeper degradation."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.delivery.sweeper import get_sweeper_state
from app.models import NotificationDelivery, NotificationDlq, WebhookSubscription

router = APIRouter()


class ConsumersHealth(BaseModel):
    kafka: str
    nats: str


class SubscriptionsHealth(BaseModel):
    total: int
    enabled: int


class DeliveriesHealth(BaseModel):
    pending: int
    failed: int
    delivered_24h: int


class DlqHealth(BaseModel):
    total: int
    recent: int


class SweeperHealth(BaseModel):
    running: bool
    last_run_at: str | None
    last_run_result: str


class HealthResponse(BaseModel):
    status: str
    db: str
    event_bus_mode: str
    consumers: ConsumersHealth
    subscriptions: SubscriptionsHealth
    deliveries: DeliveriesHealth
    dlq: DlqHealth
    sweeper: SweeperHealth


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    consumer = request.app.state.consumer

    now = datetime.now(UTC)
    day_ago = now - timedelta(hours=24)
    hour_ago = now - timedelta(hours=1)
    dlq_cutoff = now - timedelta(seconds=settings.health_degraded_dlq_window)

    db_status = "ok"
    overall = "ok"
    subs_total = subs_enabled = 0
    deliv_pending = deliv_failed = deliv_24h = 0
    dlq_total = dlq_recent = 0
    recent_sub_failure = False

    try:
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))
            subs_total = int(
                (await session.scalar(select(func.count(WebhookSubscription.id)))) or 0
            )
            subs_enabled = int(
                (
                    await session.scalar(
                        select(func.count(WebhookSubscription.id)).where(
                            WebhookSubscription.enabled.is_(True)
                        )
                    )
                )
                or 0
            )
            recent_sub_failure = bool(
                await session.scalar(
                    select(func.count(WebhookSubscription.id)).where(
                        WebhookSubscription.enabled.is_(True),
                        WebhookSubscription.last_delivery_status == "failed",
                        WebhookSubscription.last_delivery_at > hour_ago,
                    )
                )
            )
            deliv_pending = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDelivery.id)).where(
                            NotificationDelivery.status == "pending"
                        )
                    )
                )
                or 0
            )
            deliv_failed = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDelivery.id)).where(
                            NotificationDelivery.status == "failed"
                        )
                    )
                )
                or 0
            )
            deliv_24h = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDelivery.id)).where(
                            NotificationDelivery.status == "delivered",
                            NotificationDelivery.delivered_at > day_ago,
                        )
                    )
                )
                or 0
            )
            dlq_total = int((await session.scalar(select(func.count(NotificationDlq.id)))) or 0)
            dlq_recent = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDlq.id)).where(
                            NotificationDlq.moved_to_dlq_at > dlq_cutoff
                        )
                    )
                )
                or 0
            )
    except Exception:
        db_status = "fail"
        overall = "degraded"

    if recent_sub_failure or dlq_recent > 0:
        overall = "degraded"

    sw = get_sweeper_state()
    last_run_at = sw.get("last_run_at")
    if settings.delivery_enabled and not sw.get("running"):
        overall = "degraded"
    elif settings.delivery_enabled and last_run_at is not None:
        if (now - last_run_at).total_seconds() > settings.health_degraded_delivery_age:
            overall = "degraded"

    consumer_map = (
        consumer.statuses()
        if hasattr(consumer, "statuses")
        else {"kafka": "disabled", "nats": "disabled"}
    )
    if any(state == "stopped" for state in consumer_map.values()):
        overall = "degraded"

    return HealthResponse(
        status=overall,
        db=db_status,
        event_bus_mode=settings.event_bus_mode,
        consumers=ConsumersHealth(
            kafka=consumer_map.get("kafka", "disabled"),
            nats=consumer_map.get("nats", "disabled"),
        ),
        subscriptions=SubscriptionsHealth(total=subs_total, enabled=subs_enabled),
        deliveries=DeliveriesHealth(
            pending=deliv_pending,
            failed=deliv_failed,
            delivered_24h=deliv_24h,
        ),
        dlq=DlqHealth(total=dlq_total, recent=dlq_recent),
        sweeper=SweeperHealth(
            running=bool(sw.get("running")),
            last_run_at=last_run_at.isoformat() if last_run_at else None,
            last_run_result=str(sw.get("last_run_result", "unknown")),
        ),
    )
