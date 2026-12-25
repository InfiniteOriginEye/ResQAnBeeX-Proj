"""Health endpoint for S2 Review Dashboard (open without role headers)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import func, select, text

from app.models import ConsumerDlq, ReviewDlq, ReviewOutbox, ReviewRequest
from app.sla import get_last_sla_sweep_at

router = APIRouter()


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    now = datetime.now(UTC)
    db_status = "ok"
    pending_reviews = 0
    outbox_pending = 0
    oldest_outbox_age = 0.0
    dlq_recent = 0

    try:
        async with request.app.state.session_factory() as session:
            await session.execute(text("SELECT 1"))
            pending_reviews = int(
                (
                    await session.scalar(
                        select(func.count(ReviewRequest.id)).where(
                            ReviewRequest.status == "pending"
                        )
                    )
                )
                or 0
            )
            outbox_pending = int(
                (
                    await session.scalar(
                        select(func.count(ReviewOutbox.id)).where(
                            ReviewOutbox.published_at.is_(None)
                        )
                    )
                )
                or 0
            )
            oldest_created = await session.scalar(
                select(func.min(ReviewOutbox.created_at)).where(ReviewOutbox.published_at.is_(None))
            )
            if oldest_created is not None:
                oc = (
                    oldest_created.replace(tzinfo=UTC)
                    if oldest_created.tzinfo is None
                    else oldest_created.astimezone(UTC)
                )
                oldest_outbox_age = max(0.0, (now - oc).total_seconds())
            cutoff = now - timedelta(seconds=settings.health_degraded_dlq_window)
            rd = int(
                (
                    await session.scalar(
                        select(func.count(ReviewDlq.id)).where(ReviewDlq.failed_at >= cutoff)
                    )
                )
                or 0
            )
            cd = int(
                (
                    await session.scalar(
                        select(func.count(ConsumerDlq.id)).where(ConsumerDlq.failed_at >= cutoff)
                    )
                )
                or 0
            )
            dlq_recent = rd + cd
    except Exception:
        db_status = "error"

    last_sweep = get_last_sla_sweep_at()
    sla_sweeper_stale = False
    if settings.sla_sweeper_enabled and last_sweep is not None:
        sla_sweeper_stale = (now - last_sweep).total_seconds() > (
            2.0 * settings.sla_sweeper_interval_seconds
        )

    outbox_stale = outbox_pending > 0 and oldest_outbox_age > settings.health_degraded_outbox_age
    overall = (
        "degraded"
        if (db_status != "ok" or sla_sweeper_stale or outbox_stale or dlq_recent > 0)
        else "ok"
    )
    return {
        "status": overall,
        "service": settings.service_name,
        "database": db_status,
        "event_bus_mode": settings.event_bus_mode,
        "pending_reviews": pending_reviews,
        "outbox_pending": outbox_pending,
        "dlq_recent": dlq_recent,
        "sla_sweeper": {
            "enabled": settings.sla_sweeper_enabled,
            "stale": sla_sweeper_stale,
            "last_run_at": last_sweep.isoformat() if last_sweep else None,
        },
        "consumers": request.app.state.consumer.statuses(),
        "publishers": request.app.state.publisher.statuses(),
    }
