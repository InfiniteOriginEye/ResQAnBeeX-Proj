"""Core S10 service orchestration (raw event persistence + rollup refresh)."""

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.event_handler import record_consumer_dlq, record_raw_event
from app.aggregation.refresher import record_refresh_result
from app.aggregation.rollups import rebuild_rollups


async def process_event(
    *,
    event_type: str,
    event_id: uuid.UUID,
    payload: dict[str, Any],
    session: AsyncSession,
    bus: str = "unknown",
) -> bool:
    return await record_raw_event(
        session,
        event_type=event_type,
        event_id=event_id,
        payload=payload,
        bus=bus,
    )


async def run_manual_rollup_refresh(
    session_factory: async_sessionmaker[AsyncSession],
    lookback_days: int,
) -> tuple[int, datetime]:
    t0 = time.perf_counter()
    try:
        rows = await rebuild_rollups(session_factory, lookback_days)
        now = datetime.now(UTC)
        record_refresh_result("ok", time.perf_counter() - t0, at=now)
        return rows, now
    except Exception:
        record_refresh_result("fail", time.perf_counter() - t0)
        raise


__all__ = ["process_event", "record_consumer_dlq", "run_manual_rollup_refresh"]
