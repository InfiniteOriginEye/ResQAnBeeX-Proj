"""Background sweeper that auto-aborts missions stuck in status='assigned' past timeout."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import and_, case, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.fleet.registry import FleetRegistry
from app.lifecycle import InvalidTransition, MissionNotFound, abort_mission
from app.metrics import (
    MISSIONS_AUTO_ABORTED_TOTAL,
    TIMEOUT_SWEEPER_LAST_RUN_TIMESTAMP,
    TIMEOUT_SWEEPER_LATENCY_SECONDS,
    TIMEOUT_SWEEPER_RUNS_TOTAL,
)
from app.models import Mission

logger = structlog.get_logger(__name__)

# Module-level state exposed to GET /health via get_sweeper_status().
_last_run_started_at: datetime | None = None
_last_run_completed_at: datetime | None = None
_last_run_result: str | None = None  # "ok" | "error" | None
_last_aborted_count: int = 0


def reset_sweeper_state() -> None:
    """Reset module-level sweeper state (used by unit tests)."""
    global _last_run_started_at, _last_run_completed_at
    global _last_run_result, _last_aborted_count
    _last_run_started_at = None
    _last_run_completed_at = None
    _last_run_result = None
    _last_aborted_count = 0


def set_sweeper_state_for_test(
    *,
    last_run_started_at: datetime | None = None,
    last_run_completed_at: datetime | None = None,
    last_run_result: str | None = None,
    last_aborted_count: int = 0,
) -> None:
    """Override module-level sweeper state (used by health endpoint tests)."""
    global _last_run_started_at, _last_run_completed_at
    global _last_run_result, _last_aborted_count
    _last_run_started_at = last_run_started_at
    _last_run_completed_at = last_run_completed_at
    _last_run_result = last_run_result
    _last_aborted_count = last_aborted_count


def get_sweeper_status(settings: Settings, uptime_seconds: float | None = None) -> dict[str, Any]:
    """Return sweeper status snapshot for GET /health."""
    enabled = settings.timeout_sweeper_enabled
    poll_seconds = settings.timeout_sweeper_poll_seconds
    now = datetime.now(UTC)

    if not enabled:
        status = "disabled"
    elif _last_run_completed_at is None:
        status = "starting"
        if uptime_seconds is not None and uptime_seconds > (2.0 * poll_seconds + 10.0):
            status = "stale"
    else:
        completed_utc = (
            _last_run_completed_at.replace(tzinfo=UTC)
            if _last_run_completed_at.tzinfo is None
            else _last_run_completed_at.astimezone(UTC)
        )
        age_seconds = (now - completed_utc).total_seconds()
        status = "running" if age_seconds <= (2.0 * poll_seconds) else "stale"

    return {
        "enabled": enabled,
        "dry_run": settings.timeout_sweeper_dry_run,
        "poll_seconds": poll_seconds,
        "last_run_started_at": _last_run_started_at.isoformat() if _last_run_started_at else None,
        "last_run_completed_at": (
            _last_run_completed_at.isoformat() if _last_run_completed_at else None
        ),
        "last_run_result": _last_run_result,
        "last_aborted_count": _last_aborted_count,
        "status": status,
    }


def _to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def sweep_once(
    session_factory: async_sessionmaker[AsyncSession],
    registry: FleetRegistry,
    settings: Settings,
) -> int:
    """Run one timeout sweep cycle for both assigned and in_progress missions.

    Reuses abort_mission() for every stuck mission. Uses SQL CASE for portable
    max(assigned_at, last_touched_at) across PostgreSQL and SQLite.
    """
    global _last_run_started_at, _last_run_completed_at
    global _last_run_result, _last_aborted_count

    _last_run_started_at = datetime.now(UTC)
    started = time.perf_counter()
    aborted_count = 0
    result_label = "error"

    try:
        # assigned_at / last_touched_at are TIMESTAMPTZ; compare with UTC-aware threshold.
        threshold = datetime.now(UTC) - timedelta(minutes=settings.mission_timeout_minutes)
        batch_size = settings.timeout_sweeper_batch_size

        assigned_timeout_base = case(
            (
                and_(
                    Mission.last_touched_at.is_not(None),
                    Mission.last_touched_at > Mission.assigned_at,
                ),
                Mission.last_touched_at,
            ),
            else_=Mission.assigned_at,
        )

        async with session_factory() as session:
            assigned_rows = (
                await session.execute(
                    select(Mission.id, assigned_timeout_base.label("timeout_base"))
                    .where(
                        Mission.status == "assigned",
                        Mission.assigned_at.is_not(None),
                        assigned_timeout_base < threshold,
                    )
                    .order_by(assigned_timeout_base.asc())
                    .limit(batch_size)
                )
            ).all()

            in_progress_rows = (
                await session.execute(
                    select(Mission.id, Mission.last_touched_at.label("timeout_base"))
                    .where(
                        Mission.status == "in_progress",
                        Mission.last_touched_at.is_not(None),
                        Mission.last_touched_at < threshold,
                    )
                    .order_by(Mission.last_touched_at.asc())
                    .limit(batch_size)
                )
            ).all()

        candidates: list[tuple[datetime, str, Any]] = []
        for mid, base_ts in assigned_rows:
            candidates.append((_to_utc(base_ts), "assigned", mid))
        for mid, base_ts in in_progress_rows:
            candidates.append((_to_utc(base_ts), "in_progress", mid))
        candidates.sort(key=lambda item: item[0])
        selected = candidates[:batch_size]

        if not selected:
            logger.debug("s3.timeout_sweeper.no_stuck_missions")
            result_label = "ok"
            _last_run_result = "ok"
            _last_aborted_count = 0
            return 0

        for _, orig_status, mission_id in selected:
            reason = (
                f"auto_timeout_in_progress_{settings.mission_timeout_minutes}m"
                if orig_status == "in_progress"
                else f"auto_timeout_{settings.mission_timeout_minutes}m"
            )
            if settings.timeout_sweeper_dry_run:
                logger.info(
                    "s3.timeout_sweeper.dry_run_would_abort",
                    mission_id=str(mission_id),
                    status=orig_status,
                    reason=reason,
                )
                aborted_count += 1
                continue

            try:
                async with session_factory() as mission_session:
                    mission = await abort_mission(
                        mission_id=mission_id,
                        reason=reason,
                        session=mission_session,
                        registry=registry,
                        aborted_topic=settings.kafka_publish_topic_mission_aborted,
                        fleet_state_topic=settings.kafka_publish_topic_fleet_state,
                    )
                if mission is not None:
                    aborted_count += 1
                    logger.info(
                        "s3.timeout_sweeper.aborted",
                        mission_id=str(mission_id),
                        incident_id=str(mission.incident_id),
                        base_id=mission.nearest_base,
                        previous_status=orig_status,
                        reason=reason,
                    )
            except MissionNotFound:
                logger.warning(
                    "s3.timeout_sweeper.mission_disappeared",
                    mission_id=str(mission_id),
                )
            except InvalidTransition as exc:
                logger.info(
                    "s3.timeout_sweeper.race_operator_won",
                    mission_id=str(mission_id),
                    detail=str(exc),
                )
            except Exception as exc:
                logger.error(
                    "s3.timeout_sweeper.abort_failed",
                    mission_id=str(mission_id),
                    error=str(exc),
                    error_type=type(exc).__name__,
                )

        result_label = "ok"
        _last_run_result = "ok"
        _last_aborted_count = aborted_count
        return aborted_count
    except Exception as exc:
        result_label = "error"
        _last_run_result = "error"
        logger.error(
            "s3.timeout_sweeper.sweep_failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise
    finally:
        elapsed = time.perf_counter() - started
        _last_run_completed_at = datetime.now(UTC)
        TIMEOUT_SWEEPER_RUNS_TOTAL.labels(result=result_label).inc()
        TIMEOUT_SWEEPER_LATENCY_SECONDS.observe(elapsed)
        TIMEOUT_SWEEPER_LAST_RUN_TIMESTAMP.set(_last_run_completed_at.timestamp())
        if aborted_count > 0:
            MISSIONS_AUTO_ABORTED_TOTAL.inc(aborted_count)


async def sweeper_loop(
    session_factory: async_sessionmaker[AsyncSession],
    registry: FleetRegistry,
    settings: Settings,
) -> None:
    """Background task running sweep_once() on the configured interval until cancelled."""
    logger.info(
        "s3.timeout_sweeper.started",
        poll_seconds=settings.timeout_sweeper_poll_seconds,
        timeout_minutes=settings.mission_timeout_minutes,
        dry_run=settings.timeout_sweeper_dry_run,
        batch_size=settings.timeout_sweeper_batch_size,
    )
    while True:
        try:
            await sweep_once(
                session_factory=session_factory,
                registry=registry,
                settings=settings,
            )
        except asyncio.CancelledError:
            logger.info("s3.timeout_sweeper.cancelled")
            raise
        except Exception:
            # Already logged in sweep_once; sleep and retry next cycle.
            pass
        try:
            await asyncio.sleep(settings.timeout_sweeper_poll_seconds)
        except asyncio.CancelledError:
            logger.info("s3.timeout_sweeper.cancelled")
            raise
