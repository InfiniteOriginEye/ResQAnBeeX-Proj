"""Startup bootstrap sync and periodic reconciliation loop against S3 GET /api/v1/fleet-state."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.s3_client import S3Client
from app.config import Settings
from app.metrics import (
    FLEET_SYNC_BASES_APPLIED_TOTAL,
    FLEET_SYNC_LAST_ERROR_TIMESTAMP,
    FLEET_SYNC_LAST_SUCCESS_TIMESTAMP,
    FLEET_SYNC_RUNS_TOTAL,
)
from app.service_fleet_state import apply_bootstrap_snapshot

logger = structlog.get_logger(__name__)

_BOOTSTRAP_BACKOFF_SECONDS = [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0]

# Module-level state exposed to GET /health via get_bootstrap_status().
_bootstrap_completed: bool = False
_bootstrap_in_progress: bool = False
_last_bootstrap_attempt_at: datetime | None = None
_last_bootstrap_success_at: datetime | None = None
_last_bootstrap_error: str | None = None


def reset_bootstrap_state() -> None:
    """Reset module-level bootstrap state (used by unit tests and app startup)."""
    global _bootstrap_completed, _bootstrap_in_progress
    global _last_bootstrap_attempt_at, _last_bootstrap_success_at, _last_bootstrap_error
    _bootstrap_completed = False
    _bootstrap_in_progress = False
    _last_bootstrap_attempt_at = None
    _last_bootstrap_success_at = None
    _last_bootstrap_error = None


def set_bootstrap_state_for_test(
    *,
    completed: bool = False,
    in_progress: bool = False,
    last_attempt_at: datetime | None = None,
    last_success_at: datetime | None = None,
    last_error: str | None = None,
) -> None:
    """Override module-level bootstrap state (used by health/gating tests)."""
    global _bootstrap_completed, _bootstrap_in_progress
    global _last_bootstrap_attempt_at, _last_bootstrap_success_at, _last_bootstrap_error
    _bootstrap_completed = completed
    _bootstrap_in_progress = in_progress
    _last_bootstrap_attempt_at = last_attempt_at
    _last_bootstrap_success_at = last_success_at
    _last_bootstrap_error = last_error


def get_bootstrap_status(settings: Settings) -> dict[str, Any]:
    """Return bootstrap sync snapshot for GET /health."""
    enabled = settings.fleet_sync_enabled
    return {
        "enabled": enabled,
        "completed": _bootstrap_completed,
        "in_progress": _bootstrap_in_progress,
        "last_attempt_at": (
            _last_bootstrap_attempt_at.isoformat() if _last_bootstrap_attempt_at else None
        ),
        "last_success_at": (
            _last_bootstrap_success_at.isoformat() if _last_bootstrap_success_at else None
        ),
        "last_error": _last_bootstrap_error,
        "triage_consumer_gated": enabled and not _bootstrap_completed,
    }


async def bootstrap_once(
    s3_client: S3Client,
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[int, int]:
    """Fetch S3 fleet state once and apply each base in its own DB session/transaction.

    Returns (applied_count, skipped_count).
    """
    response = await s3_client.fetch_fleet_state()
    applied = 0
    skipped = 0
    for base_snapshot in response.bases:
        try:
            async with session_factory() as session:
                was_applied = await apply_bootstrap_snapshot(
                    base_snapshot, response.snapshot_at, session
                )
            if was_applied:
                applied += 1
                FLEET_SYNC_BASES_APPLIED_TOTAL.labels(result="ok").inc()
            else:
                skipped += 1
                FLEET_SYNC_BASES_APPLIED_TOTAL.labels(result="skipped").inc()
        except Exception as exc:
            logger.error(
                "s6.bootstrap.base_failed",
                base_id=base_snapshot.base_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )
    return applied, skipped


async def bootstrap_loop(
    s3_client: S3Client,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    ready_event: asyncio.Event | None = None,
) -> None:
    """Retry bootstrap with exponential backoff until success, then reconcile periodically."""
    global _bootstrap_completed, _bootstrap_in_progress
    global _last_bootstrap_attempt_at, _last_bootstrap_success_at, _last_bootstrap_error

    # Phase 1: bootstrap until success
    attempt = 0
    while not _bootstrap_completed:
        _bootstrap_in_progress = True
        _last_bootstrap_attempt_at = datetime.now(UTC)
        try:
            applied, skipped = await bootstrap_once(s3_client, session_factory)
            _bootstrap_completed = True
            _last_bootstrap_success_at = datetime.now(UTC)
            _last_bootstrap_error = None
            if ready_event is not None:
                ready_event.set()
            logger.info(
                "s6.bootstrap.completed",
                applied=applied,
                skipped=skipped,
                attempt=attempt,
            )
            FLEET_SYNC_RUNS_TOTAL.labels(result="ok", phase="bootstrap").inc()
            FLEET_SYNC_LAST_SUCCESS_TIMESTAMP.set(_last_bootstrap_success_at.timestamp())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _last_bootstrap_error = str(exc)
            now = datetime.now(UTC)
            logger.warning("s6.bootstrap.failed", attempt=attempt, error=str(exc))
            FLEET_SYNC_RUNS_TOTAL.labels(result="fail", phase="bootstrap").inc()
            FLEET_SYNC_LAST_ERROR_TIMESTAMP.set(now.timestamp())
            sleep_seconds = _BOOTSTRAP_BACKOFF_SECONDS[
                min(attempt, len(_BOOTSTRAP_BACKOFF_SECONDS) - 1)
            ]
            attempt += 1
            await asyncio.sleep(sleep_seconds)
        finally:
            _bootstrap_in_progress = False

    # Phase 2: periodic reconciliation
    while True:
        await asyncio.sleep(settings.fleet_sync_interval_seconds)
        _last_bootstrap_attempt_at = datetime.now(UTC)
        try:
            applied, skipped = await bootstrap_once(s3_client, session_factory)
            _last_bootstrap_success_at = datetime.now(UTC)
            _last_bootstrap_error = None
            logger.debug("s6.fleet_sync.reconciled", applied=applied, skipped=skipped)
            FLEET_SYNC_RUNS_TOTAL.labels(result="ok", phase="reconcile").inc()
            FLEET_SYNC_LAST_SUCCESS_TIMESTAMP.set(_last_bootstrap_success_at.timestamp())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _last_bootstrap_error = str(exc)
            now = datetime.now(UTC)
            logger.warning("s6.fleet_sync.reconcile_failed", error=str(exc))
            FLEET_SYNC_RUNS_TOTAL.labels(result="fail", phase="reconcile").inc()
            FLEET_SYNC_LAST_ERROR_TIMESTAMP.set(now.timestamp())
