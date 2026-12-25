"""Persist incoming pipeline events idempotently into raw_events (and malformed to DLQ)."""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import EVENTS_CONSUMED_TOTAL, RAW_EVENTS_WRITTEN_TOTAL
from app.models import ConsumerDlq, RawEvent

logger = structlog.get_logger(__name__)

# Ordered timestamp field lookup per event_type
_TIMESTAMP_FIELDS: dict[str, tuple[str, ...]] = {
    "incidents.created": ("ingested_at", "occurred_at"),
    "triage.completed": ("triaged_at",),
    "dispatch.ready": ("decided_at",),
    "dispatch.blocked": ("decided_at",),
    "mission.assigned": ("assigned_at",),
    "mission.started": ("in_progress_at",),
    "mission.completed": ("completed_at",),
    "mission.aborted": ("aborted_at",),
    "mission.rejected": ("rejected_at",),
}


def parse_timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError:
            return None
    return None


def extract_occurred_at(event_type: str, payload: dict[str, Any]) -> datetime:
    for field in _TIMESTAMP_FIELDS.get(event_type, ("occurred_at", "created_at")):
        parsed = parse_timestamp(payload.get(field))
        if parsed is not None:
            return parsed
    return datetime.now(UTC)


async def record_raw_event(
    session: AsyncSession,
    *,
    event_type: str,
    event_id: uuid.UUID,
    payload: dict[str, Any],
    bus: str = "unknown",
) -> bool:
    """Insert event into raw_events; returns True if newly inserted, False on duplicate."""
    EVENTS_CONSUMED_TOTAL.labels(bus=bus, event_type=event_type).inc()
    now = datetime.now(UTC)
    row = RawEvent(
        id=uuid.uuid4(),
        event_type=event_type,
        event_id=event_id,
        occurred_at=extract_occurred_at(event_type, payload),
        received_at=now,
        payload=payload,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.debug("s10.event.duplicate_skipped", event_type=event_type, event_id=str(event_id))
        return False

    RAW_EVENTS_WRITTEN_TOTAL.inc()
    return True


async def record_consumer_dlq(
    session: AsyncSession,
    *,
    bus: str,
    topic: str,
    raw_bytes: bytes,
    error: str,
) -> None:
    now = datetime.now(UTC)
    session.add(
        ConsumerDlq(
            id=uuid.uuid4(),
            source_bus=bus,
            source_topic=topic,
            raw_message=raw_bytes.decode("utf-8", errors="replace"),
            last_error=error,
            attempts=1,
            created_at=now,
            failed_at=now,
        )
    )
    await session.commit()
