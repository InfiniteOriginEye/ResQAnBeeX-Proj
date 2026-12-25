"""Background periodic rollup refresher task and health state tracking."""

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.rollups import rebuild_rollups
from app.config import Settings
from app.metrics import (
    ROLLUP_LAST_REFRESH_TIMESTAMP,
    ROLLUP_REFRESH_LATENCY_SECONDS,
    ROLLUP_REFRESH_RUNS_TOTAL,
)

logger = structlog.get_logger(__name__)

_state: dict[str, Any] = {
    "last_run_at": None,
    "last_run_result": None,
}


def reset_refresh_state() -> None:
    _state["last_run_at"] = None
    _state["last_run_result"] = None


def set_refresh_state_for_test(
    *, last_run_at: datetime | None = None, last_run_result: str | None = None
) -> None:
    _state["last_run_at"] = last_run_at
    _state["last_run_result"] = last_run_result


def get_refresh_status(settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    ref = now or datetime.now(UTC)
    last_at: datetime | None = _state["last_run_at"]
    stale = False
    if settings.rollup_refresh_enabled and last_at is not None:
        stale = (ref - last_at).total_seconds() > settings.health_degraded_refresh_age
    return {
        "last_run_at": last_at.isoformat() if last_at else None,
        "last_run_result": _state["last_run_result"],
        "refresh_interval_seconds": settings.rollup_refresh_seconds,
        "stale": stale,
    }


def record_refresh_result(result: str, latency_seconds: float, at: datetime | None = None) -> None:
    now = at or datetime.now(UTC)
    _state["last_run_at"] = now
    _state["last_run_result"] = result
    ROLLUP_REFRESH_RUNS_TOTAL.labels(result=result).inc()
    ROLLUP_REFRESH_LATENCY_SECONDS.observe(latency_seconds)
    if result == "ok":
        ROLLUP_LAST_REFRESH_TIMESTAMP.set(now.timestamp())


async def rollup_refresh_loop(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    initial_delay_seconds: float = 10.0,
) -> None:
    if not settings.rollup_refresh_enabled:
        return
    await asyncio.sleep(initial_delay_seconds)
    while True:
        t0 = time.perf_counter()
        try:
            rows = await rebuild_rollups(session_factory, settings.rollup_lookback_days)
            record_refresh_result("ok", time.perf_counter() - t0)
            logger.info("s10.rollup.refreshed", rows_rebuilt=rows)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            record_refresh_result("fail", time.perf_counter() - t0)
            logger.error("s10.rollup.refresh_failed", error=str(exc))
        await asyncio.sleep(settings.rollup_refresh_seconds)
