"""Background delivery sweeper with bounded concurrency and backoff retry."""

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.metrics import (
    ACTIVE_SUBSCRIPTIONS_GAUGE,
    DELIVERIES_PENDING_GAUGE,
    DLQ_DEPTH_GAUGE,
    SWEEPER_LATENCY_SECONDS,
    SWEEPER_RUNS_TOTAL,
)
from app.models import NotificationDelivery, NotificationDlq, WebhookSubscription
from app.service import attempt_delivery

logger = structlog.get_logger(__name__)

_sweeper_state: dict[str, Any] = {
    "running": False,
    "last_run_at": None,
    "last_run_result": "starting",
}


def reset_sweeper_state() -> None:
    _sweeper_state["running"] = False
    _sweeper_state["last_run_at"] = None
    _sweeper_state["last_run_result"] = "starting"


def get_sweeper_state() -> dict[str, Any]:
    return dict(_sweeper_state)


async def _refresh_gauges(session: AsyncSession) -> None:
    pending = await session.scalar(
        select(func.count(NotificationDelivery.id)).where(
            NotificationDelivery.status.in_(["pending", "failed"])
        )
    )
    dlq = await session.scalar(select(func.count(NotificationDlq.id)))
    en_true = await session.scalar(
        select(func.count(WebhookSubscription.id)).where(WebhookSubscription.enabled.is_(True))
    )
    en_false = await session.scalar(
        select(func.count(WebhookSubscription.id)).where(WebhookSubscription.enabled.is_(False))
    )
    DELIVERIES_PENDING_GAUGE.set(int(pending or 0))
    DLQ_DEPTH_GAUGE.set(int(dlq or 0))
    ACTIVE_SUBSCRIPTIONS_GAUGE.labels(enabled="true").set(int(en_true or 0))
    ACTIVE_SUBSCRIPTIONS_GAUGE.labels(enabled="false").set(int(en_false or 0))


async def sweep_deliveries_once(
    session_factory: async_sessionmaker[AsyncSession],
    http_client: httpx.AsyncClient,
    *,
    batch_size: int = 50,
    max_concurrent: int = 10,
    max_attempts: int = 10,
    backoff_seconds: list[float] | None = None,
    timeout_seconds: float = 10.0,
    update_health_state: bool = True,
) -> dict[str, int]:
    t0 = time.perf_counter()
    delays = (
        backoff_seconds
        if backoff_seconds is not None
        else [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 60.0, 120.0, 300.0]
    )
    now = datetime.now(UTC)
    stats = {"selected": 0, "delivered": 0, "failed": 0, "dlq": 0}

    async with session_factory() as session:
        stmt = (
            select(NotificationDelivery.id)
            .where(
                NotificationDelivery.status.in_(["pending", "failed"]),
                or_(
                    NotificationDelivery.next_retry_at.is_(None),
                    NotificationDelivery.next_retry_at <= now,
                ),
            )
            .order_by(NotificationDelivery.created_at.asc(), NotificationDelivery.id.asc())
            .limit(batch_size)
        )
        delivery_ids = list((await session.scalars(stmt)).all())

    stats["selected"] = len(delivery_ids)
    sem = asyncio.Semaphore(max(1, max_concurrent))

    async def _run_one(did) -> str:
        async with sem:
            try:
                async with session_factory() as session:
                    return await attempt_delivery(
                        delivery_id=did,
                        session=session,
                        http_client=http_client,
                        max_attempts=max_attempts,
                        backoff_seconds=delays,
                        timeout_seconds=timeout_seconds,
                    )
            except Exception as exc:
                logger.error("s8.sweeper.delivery_error", delivery_id=str(did), error=str(exc))
                return "failed"

    results = await asyncio.gather(*(_run_one(did) for did in delivery_ids))
    for outcome in results:
        if outcome in stats:
            stats[outcome] += 1

    async with session_factory() as session:
        await _refresh_gauges(session)

    elapsed = time.perf_counter() - t0
    SWEEPER_LATENCY_SECONDS.observe(elapsed)
    SWEEPER_RUNS_TOTAL.labels(result="ok").inc()
    if update_health_state:
        _sweeper_state["last_run_at"] = datetime.now(UTC)
        _sweeper_state["last_run_result"] = "ok"
    return stats


async def delivery_sweeper_loop(
    session_factory: async_sessionmaker[AsyncSession],
    http_client: httpx.AsyncClient,
    *,
    poll_seconds: float = 5.0,
    batch_size: int = 50,
    max_concurrent: int = 10,
    max_attempts: int = 10,
    backoff_seconds: list[float] | None = None,
    timeout_seconds: float = 10.0,
    stop_event: asyncio.Event | None = None,
) -> None:
    _sweeper_state["running"] = True
    try:
        while stop_event is None or not stop_event.is_set():
            try:
                await sweep_deliveries_once(
                    session_factory=session_factory,
                    http_client=http_client,
                    batch_size=batch_size,
                    max_concurrent=max_concurrent,
                    max_attempts=max_attempts,
                    backoff_seconds=backoff_seconds,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as exc:
                SWEEPER_RUNS_TOTAL.labels(result="error").inc()
                _sweeper_state["last_run_at"] = datetime.now(UTC)
                _sweeper_state["last_run_result"] = f"error: {exc}"
                logger.error("s8.sweeper.cycle_error", error=str(exc))

            if stop_event is None:
                await asyncio.sleep(poll_seconds)
            else:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
                except TimeoutError:
                    pass
    finally:
        _sweeper_state["running"] = False
