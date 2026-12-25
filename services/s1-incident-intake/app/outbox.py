"""Transactional outbox sweeper with all-or-fail retries, backoff, and DLQ.

Note (§4.2): When EVENT_BUS_MODE=both, CompositePublisher publishes sequentially to
NATS then Kafka. If either fails, the entire row stays unpublished (`published_at` NULL)
and is retried next sweep. Partial publish is tolerable because downstream NATS and
Kafka consumers MUST be idempotent on `incident_id`.
"""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.metrics import (
    DLQ_DEPTH_GAUGE,
    EVENT_PUBLISH_ATTEMPTS_TOTAL,
    EVENT_PUBLISH_FAILURES_TOTAL,
    OUTBOX_PENDING_GAUGE,
)
from app.models import IncidentDlq, IncidentOutbox
from app.publishers.composite import BusPublishError, CompositePublisher

logger = structlog.get_logger(__name__)


async def _update_queue_gauges(session: AsyncSession) -> None:
    pending = await session.scalar(
        select(func.count(IncidentOutbox.id)).where(IncidentOutbox.published_at.is_(None))
    )
    dlq = await session.scalar(select(func.count(IncidentDlq.id)))
    OUTBOX_PENDING_GAUGE.set(int(pending or 0))
    DLQ_DEPTH_GAUGE.set(int(dlq or 0))


async def _move_to_dlq(session: AsyncSession, row: IncidentOutbox, error_text: str) -> None:
    now = datetime.now(UTC)
    dlq_row = IncidentDlq(
        id=row.id,
        incident_id=row.incident_id,
        payload=row.payload,
        attempts=row.attempts,
        last_error=error_text,
        published_at=None,
        created_at=row.created_at,
        failed_at=now,
    )
    session.add(dlq_row)
    await session.execute(delete(IncidentOutbox).where(IncidentOutbox.id == row.id))
    logger.error(
        "outbox.moved_to_dlq",
        incident_id=str(row.incident_id),
        outbox_id=str(row.id),
        attempts=row.attempts,
        error=error_text,
    )


async def _publish_row_with_retries(
    row: IncidentOutbox,
    publisher: CompositePublisher,
    backoff_seconds: list[float],
    max_attempts: int,
    sleep_fn: Callable[[float], Any] = asyncio.sleep,
) -> tuple[bool, int, str]:
    """Attempt up to len(backoff_seconds) tries per sweep (capped by max_attempts).

    Returns (succeeded, attempts_used, last_error).
    """
    remaining_budget = max(1, max_attempts - row.attempts)
    tries_this_sweep = min(max(1, len(backoff_seconds)), remaining_budget)
    attempts_used = 0
    last_error = ""

    for attempt_idx in range(tries_this_sweep):
        attempts_used += 1
        t0 = time.perf_counter()
        try:
            await publisher.publish(row.payload)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            for pub in publisher.publishers:
                EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus=pub.name, result="ok").inc()
                logger.info(
                    "kafka.publish.ok" if pub.name == "kafka" else "nats.publish.ok",
                    incident_id=str(row.incident_id),
                    topic=pub.topic,
                    latency_ms=latency_ms,
                )
            return True, attempts_used, ""
        except BusPublishError as exc:
            last_error = f"{exc.bus}: {exc.error}"
            EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus=exc.bus, result="fail").inc()
            EVENT_PUBLISH_FAILURES_TOTAL.labels(bus=exc.bus).inc()
            event_name = "kafka.publish.failed" if exc.bus == "kafka" else "nats.publish.failed"
            logger.warning(
                event_name,
                incident_id=str(row.incident_id),
                attempt=row.attempts + attempts_used,
                bus=exc.bus,
                error=exc.error,
            )
            if attempt_idx < tries_this_sweep - 1:
                await sleep_fn(backoff_seconds[attempt_idx])
        except Exception as exc:
            last_error = str(exc)
            EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus="unknown", result="fail").inc()
            EVENT_PUBLISH_FAILURES_TOTAL.labels(bus="unknown").inc()
            logger.warning(
                "kafka.publish.failed",
                incident_id=str(row.incident_id),
                attempt=row.attempts + attempts_used,
                bus="unknown",
                error=last_error,
            )
            if attempt_idx < tries_this_sweep - 1:
                await sleep_fn(backoff_seconds[attempt_idx])

    return False, attempts_used, last_error


async def sweep_outbox_once(
    session_factory: async_sessionmaker[AsyncSession],
    publisher: CompositePublisher,
    *,
    max_attempts: int = 10,
    backoff_seconds: list[float] | None = None,
    batch_size: int = 50,
    sleep_fn: Callable[[float], Any] = asyncio.sleep,
) -> dict[str, int]:
    """Process one batch of unpublished outbox rows. Safe to call directly in tests."""
    delays = backoff_seconds if backoff_seconds is not None else [1.0, 2.0, 4.0]
    stats = {"processed": 0, "published": 0, "failed": 0, "dlq": 0}

    async with session_factory() as session:
        stmt = (
            select(IncidentOutbox)
            .where(IncidentOutbox.published_at.is_(None))
            .order_by(IncidentOutbox.created_at.asc())
            .limit(batch_size)
        )
        rows = list((await session.scalars(stmt)).all())

        for row in rows:
            stats["processed"] += 1
            if not publisher.publishers:
                row.attempts += 1
                row.published_at = datetime.now(UTC)
                stats["published"] += 1
                continue

            ok, attempts_used, last_error = await _publish_row_with_retries(
                row=row,
                publisher=publisher,
                backoff_seconds=delays,
                max_attempts=max_attempts,
                sleep_fn=sleep_fn,
            )
            row.attempts += attempts_used

            if ok:
                row.published_at = datetime.now(UTC)
                row.last_error = None
                stats["published"] += 1
            else:
                row.last_error = last_error
                stats["failed"] += 1
                if row.attempts >= max_attempts:
                    await _move_to_dlq(session, row, last_error)
                    stats["dlq"] += 1

        await session.commit()
        await _update_queue_gauges(session)

    return stats


async def outbox_sweeper_loop(
    session_factory: async_sessionmaker[AsyncSession],
    publisher: CompositePublisher,
    *,
    poll_seconds: float = 5.0,
    max_attempts: int = 10,
    backoff_seconds: list[float] | None = None,
    batch_size: int = 50,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Background asyncio task polling incident_outbox every `poll_seconds`."""
    while stop_event is None or not stop_event.is_set():
        try:
            await sweep_outbox_once(
                session_factory=session_factory,
                publisher=publisher,
                max_attempts=max_attempts,
                backoff_seconds=backoff_seconds,
                batch_size=batch_size,
            )
        except Exception as exc:
            logger.error("outbox.sweeper.error", error=str(exc))
        if stop_event is None:
            await asyncio.sleep(poll_seconds)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
            except TimeoutError:
                pass
