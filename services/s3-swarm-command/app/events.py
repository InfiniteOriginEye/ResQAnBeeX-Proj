"""Audit event helper and effective-timeout calculation for S3 missions (Phase 13)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Mission, MissionEvent

KNOWN_ACTORS = frozenset({"pipeline", "operator", "sweeper"})


def _to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def record_event(
    session: AsyncSession,
    mission_id: uuid.UUID,
    event_type: str,
    actor: str,
    **event_data: Any,
) -> MissionEvent:
    """Append a MissionEvent within the caller's existing DB transaction (no commit)."""
    if actor not in KNOWN_ACTORS:
        raise ValueError(f"Unknown mission event actor: {actor!r} (expected one of {KNOWN_ACTORS})")
    ev = MissionEvent(
        id=uuid.uuid4(),
        mission_id=mission_id,
        event_type=event_type,
        actor=actor,
        event_data=dict(event_data),
        created_at=datetime.now(UTC),
    )
    session.add(ev)
    return ev


def compute_effective_timeout_at(
    mission: Mission,
    timeout_minutes: int,
) -> datetime | None:
    """Compute the effective timeout deadline for an active mission, or None if terminal."""
    if mission.status not in ("assigned", "in_progress"):
        return None
    if mission.status == "in_progress":
        base_raw = mission.last_touched_at or mission.in_progress_at or mission.assigned_at
    else:
        base_raw = mission.assigned_at
        if mission.last_touched_at is not None and base_raw is not None:
            if _to_utc(mission.last_touched_at) > _to_utc(base_raw):
                base_raw = mission.last_touched_at
        elif mission.last_touched_at is not None:
            base_raw = mission.last_touched_at
    if base_raw is None:
        return _to_utc(mission.timeout_override_at) if mission.timeout_override_at else None

    base_abort = _to_utc(base_raw) + timedelta(minutes=timeout_minutes)
    if mission.timeout_override_at is not None:
        override_utc = _to_utc(mission.timeout_override_at)
        if override_utc > base_abort:
            return override_utc
    return base_abort
