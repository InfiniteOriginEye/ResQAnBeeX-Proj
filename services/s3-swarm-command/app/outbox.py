"""Transactional outbox sweeper publishing flat mission events to assigned/rejected topics."""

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
    FLEET_STATE_PUBLISH_ATTEMPTS_TOTAL,
    FLEET_STATE_PUBLISH_FAILURES_TOTAL,
    OUTBOX_PENDING_GAUGE,
)
from app.models import SwarmDlq, SwarmOutbox
from app.publishers.composite import BusPublishError, CompositePublisher

logger = structlog.get_logger(__name__)


async def _update_queue_gauges(session: AsyncSession) -> None:
    pending = await session.scalar(
        select(func.count(SwarmOutbox.id)).where(SwarmOutbox.published_at.is_(None))
    )
    dlq = await session.scalar(select(func.count(SwarmDlq.id)))
    OUTBOX_PENDING_GAUGE.set(int(pending or 0))
    DLQ_DEPTH_GAUGE.set(int(dlq or 0))


async def _move_to_dlq(session: AsyncSession, row: SwarmOutbox, error_text: str) -> None:
    dlq_row = SwarmDlq(
        id=row.id,
        mission_id=row.mission_id,
        incident_id=row.incident_id,
        topic=row.topic,
        partition_key=row.partition_key,
        payload=row.payload,
        attempts=row.attempts,
        last_error=error_text,
        published_at=None,
        created_at=row.created_at,
        failed_at=datetime.now(UTC),
    )
    session.add(dlq_row)
    await session.execute(delete(SwarmOutbox).where(SwarmOutbox.id == row.id))
    logger.error(
        "s3.outbox.moved_to_dlq",
        incident_id=str(row.incident_id),
        outbox_id=str(row.id),
        attempts=row.attempts,
        error=error_text,
    )


async def _publish_row_with_retries(
    row: SwarmOutbox,
    publisher: CompositePublisher,
    backoff_seconds: list[float],
    max_attempts: int,
    sleep_fn: Callable[[float], Any] = asyncio.sleep,
) -> tuple[bool, int, str]:
    remaining_budget = max(1, max_attempts - row.attempts)
    tries_this_sweep = min(max(1, len(backoff_seconds)), remaining_budget)
    attempts_used = 0
    last_error = ""

    for attempt_idx in range(tries_this_sweep):
        attempts_used += 1
        t0 = time.perf_counter()
        try:
            await publisher.publish(
                row.payload,
                topic_override=row.topic,
                partition_key=row.partition_key,
            )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            is_fleet_state = row.topic == "fleet.state"
            for pub in publisher.publishers:
                EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus=pub.name, result="ok").inc()
                if is_fleet_state:
                    FLEET_STATE_PUBLISH_ATTEMPTS_TOTAL.labels(bus=pub.name, result="ok").inc()
                logger.info(
                    "s3.publish.ok",
                    bus=pub.name,
                    incident_id=str(row.incident_id),
                    topic=row.topic,
                    latency_ms=latency_ms,
                )
            return True, attempts_used, ""
        except BusPublishError as exc:
            last_error = f"{exc.bus}: {exc.error}"
            EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus=exc.bus, result="fail").inc()
            EVENT_PUBLISH_FAILURES_TOTAL.labels(bus=exc.bus).inc()
            if row.topic == "fleet.state":
                FLEET_STATE_PUBLISH_ATTEMPTS_TOTAL.labels(bus=exc.bus, result="fail").inc()
                FLEET_STATE_PUBLISH_FAILURES_TOTAL.labels(bus=exc.bus).inc()
            logger.warning(
                "s3.publish.failed",
                bus=exc.bus,
                incident_id=str(row.incident_id),
                attempt=row.attempts + attempts_used,
                error=exc.error,
            )
            if attempt_idx < tries_this_sweep - 1:
                await sleep_fn(backoff_seconds[attempt_idx])
        except Exception as exc:
            last_error = str(exc)
            EVENT_PUBLISH_ATTEMPTS_TOTAL.labels(bus="unknown", result="fail").inc()
            EVENT_PUBLISH_FAILURES_TOTAL.labels(bus="unknown").inc()
            logger.warning(
                "s3.publish.failed",
                bus="unknown",
                incident_id=str(row.incident_id),
                attempt=row.attempts + attempts_used,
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
    delays = backoff_seconds if backoff_seconds is not None else [1.0, 2.0, 4.0]
    stats = {"processed": 0, "published": 0, "failed": 0, "dlq": 0}

    async with session_factory() as session:
        stmt = (
            select(SwarmOutbox)
            .where(SwarmOutbox.published_at.is_(None))
            .order_by(SwarmOutbox.created_at.asc())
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
            logger.error("s3.outbox.sweeper_error", error=str(exc))
        if stop_event is None:
            await asyncio.sleep(poll_seconds)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
            except TimeoutError:
                pass
