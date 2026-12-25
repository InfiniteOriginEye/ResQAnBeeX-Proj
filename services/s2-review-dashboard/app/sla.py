"""Background SLA sweeper loop for S2 Review Dashboard."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.metrics import REVIEW_SLA_SWEEPER_LAST_RUN_TS
from app.service import auto_approve_expired_sla

logger = structlog.get_logger(__name__)

_last_run_at: datetime | None = None


def get_last_sla_sweep_at() -> datetime | None:
    return _last_run_at


def set_last_sla_sweep_at(dt: datetime | None) -> None:
    global _last_run_at
    _last_run_at = dt
    if dt is not None:
        REVIEW_SLA_SWEEPER_LAST_RUN_TS.set(dt.timestamp())


def reset_sla_state() -> None:
    global _last_run_at
    _last_run_at = None


async def sweep_sla_once(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    publish_topic: str = "incidents.approved",
) -> int:
    async with session_factory() as session:
        count = await auto_approve_expired_sla(session, publish_topic=publish_topic)
    set_last_sla_sweep_at(datetime.now(UTC))
    if count:
        logger.info("s2.sla.auto_approved", count=count)
    return count


async def sla_sweeper_loop(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    interval_seconds: float,
    publish_topic: str,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        t0 = time.monotonic()
        try:
            await sweep_sla_once(session_factory, publish_topic=publish_topic)
        except Exception as exc:
            logger.error("s2.sla.sweep_error", error=str(exc))
        elapsed = time.monotonic() - t0
        wait_for = max(0.1, interval_seconds - elapsed)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_for)
        except TimeoutError:
            continue
