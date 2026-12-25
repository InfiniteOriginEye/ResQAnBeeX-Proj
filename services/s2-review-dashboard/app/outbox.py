"""Transactional outbox sweeper for S2 `incidents.approved` events."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.metrics import DLQ_DEPTH_GAUGE, OUTBOX_PENDING_GAUGE
from app.models import ConsumerDlq, ReviewDlq, ReviewOutbox
from app.publishers import CompositePublisher

logger = structlog.get_logger(__name__)

_last_sweep_at: datetime | None = None


def get_last_outbox_sweep_at() -> datetime | None:
    return _last_sweep_at


def set_last_outbox_sweep_at(dt: datetime | None) -> None:
    global _last_sweep_at
    _last_sweep_at = dt


async def sweep_outbox_once(
    session_factory: async_sessionmaker[AsyncSession],
    publisher: CompositePublisher,
    *,
    max_attempts: int = 10,
    batch_size: int = 50,
) -> int:
    published = 0
    now = datetime.now(UTC)
    async with session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(ReviewOutbox)
                    .where(ReviewOutbox.published_at.is_(None))
                    .order_by(ReviewOutbox.created_at.asc())
                    .limit(batch_size)
                )
            ).all()
        )
        for row in rows:
            try:
                await publisher.publish(
                    row.payload,
                    topic_override=row.topic,
                    partition_key=str(row.incident_id),
                )
                row.published_at = datetime.now(UTC)
                row.last_error = None
                published += 1
            except Exception as exc:
                row.attempts += 1
                row.last_error = str(exc)
                logger.warning(
                    "s2.outbox.publish_failed",
                    id=str(row.id),
                    attempt=row.attempts,
                    error=str(exc),
                )
                if row.attempts >= max_attempts:
                    session.add(
                        ReviewDlq(
                            id=uuid.uuid4(),
                            review_request_id=row.review_request_id,
                            incident_id=row.incident_id,
                            topic=row.topic,
                            payload=row.payload,
                            attempts=row.attempts,
                            last_error=row.last_error,
                            created_at=row.created_at,
                            failed_at=datetime.now(UTC),
                        )
                    )
                    await session.execute(delete(ReviewOutbox).where(ReviewOutbox.id == row.id))
        await session.commit()
        pending = int(
            (
                await session.scalar(
                    select(func.count(ReviewOutbox.id)).where(ReviewOutbox.published_at.is_(None))
                )
            )
            or 0
        )
        rdlq = int((await session.scalar(select(func.count(ReviewDlq.id)))) or 0)
        cdlq = int((await session.scalar(select(func.count(ConsumerDlq.id)))) or 0)
        OUTBOX_PENDING_GAUGE.set(pending)
        DLQ_DEPTH_GAUGE.set(rdlq + cdlq)
    set_last_outbox_sweep_at(now)
    return published


async def outbox_sweeper_loop(
    session_factory: async_sessionmaker[AsyncSession],
    publisher: CompositePublisher,
    *,
    poll_seconds: float,
    max_attempts: int,
    batch_size: int,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            await sweep_outbox_once(
                session_factory,
                publisher,
                max_attempts=max_attempts,
                batch_size=batch_size,
            )
        except Exception as exc:
            logger.error("s2.outbox.sweep_error", error=str(exc))
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
        except TimeoutError:
            continue
