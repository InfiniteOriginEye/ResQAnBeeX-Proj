"""DLQ inspection, replay, delete, and bulk-replay helpers for S1 (incident_dlq)."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import (
    DLQ_BULK_REPLAYS_TOTAL,
    DLQ_DELETES_TOTAL,
    DLQ_DEPTH_GAUGE,
    DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL,
    DLQ_REPLAYS_TOTAL,
    OUTBOX_PENDING_GAUGE,
)
from app.models import IncidentDlq, IncidentOutbox
from app.schemas import DlqEntryOut

logger = structlog.get_logger(__name__)

PREVIEW_LIMIT = 2000
FULL_PAYLOAD_LIMIT = 20_000


class DlqNotFoundError(Exception):
    """Raised when a DLQ entry ID does not exist."""


class DlqConflictError(Exception):
    """Raised when an outbox row already exists for the DLQ entry ID."""


class BulkReplayLimitError(Exception):
    """Raised when matched DLQ entries exceed max_entries."""


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _serialize_payload(
    payload: Any, *, include_payload: bool = False
) -> tuple[str | None, int, str | None]:
    raw = json.dumps(payload, separators=(",", ":"), default=str)
    size_bytes = len(raw.encode("utf-8"))
    if include_payload:
        if len(raw) > FULL_PAYLOAD_LIMIT:
            return None, size_bytes, f"payload exceeds {FULL_PAYLOAD_LIMIT} chars limit"
        return raw, size_bytes, None
    return raw[:PREVIEW_LIMIT], size_bytes, None


def _to_entry_out(
    row: IncidentDlq, *, topic: str | None = None, include_payload: bool = False
) -> DlqEntryOut:
    preview, size_bytes, err = _serialize_payload(row.payload, include_payload=include_payload)
    return DlqEntryOut(
        id=row.id,
        dlq_type="outbox",
        failed_at=row.failed_at,
        created_at=row.created_at,
        attempts=row.attempts,
        last_error=row.last_error,
        incident_id=row.incident_id,
        topic=topic,
        payload_preview=preview,
        payload_full_size_bytes=size_bytes,
        error=err,
    )


def _build_filters(
    since: datetime | None,
    until: datetime | None,
    error_contains: str | None,
) -> list[Any]:
    conds: list[Any] = []
    since_utc = _utc(since)
    until_utc = _utc(until)
    if since_utc is not None:
        conds.append(IncidentDlq.failed_at >= since_utc)
    if until_utc is not None:
        conds.append(IncidentDlq.failed_at <= until_utc)
    if error_contains:
        conds.append(
            func.lower(func.coalesce(IncidentDlq.last_error, "")).contains(error_contains.lower())
        )
    return conds


async def _refresh_gauges(session: AsyncSession) -> None:
    pending = await session.scalar(
        select(func.count(IncidentOutbox.id)).where(IncidentOutbox.published_at.is_(None))
    )
    dlq = await session.scalar(select(func.count(IncidentDlq.id)))
    OUTBOX_PENDING_GAUGE.set(int(pending or 0))
    DLQ_DEPTH_GAUGE.set(int(dlq or 0))


async def list_dlq(
    session: AsyncSession,
    *,
    topic: str | None = None,
    dlq_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    error_contains: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[DlqEntryOut], int, int]:
    """Return (items, total_matching, outbox_total_count)."""
    outbox_total = int((await session.scalar(select(func.count(IncidentDlq.id)))) or 0)
    if dlq_type and dlq_type.strip().lower() == "consumer":
        return [], 0, outbox_total

    conds = _build_filters(since, until, error_contains)
    count_stmt = select(func.count(IncidentDlq.id))
    items_stmt = (
        select(IncidentDlq)
        .order_by(IncidentDlq.failed_at.desc(), IncidentDlq.id.desc())
        .offset(offset)
        .limit(limit)
    )
    if conds:
        count_stmt = count_stmt.where(*conds)
        items_stmt = items_stmt.where(*conds)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = list((await session.scalars(items_stmt)).all())
    return [_to_entry_out(r, topic=topic) for r in rows], total, outbox_total


async def get_dlq(
    session: AsyncSession,
    entry_id: uuid.UUID,
    *,
    topic: str | None = None,
    include_payload: bool = False,
) -> DlqEntryOut | None:
    row = await session.get(IncidentDlq, entry_id)
    if row is None:
        return None
    return _to_entry_out(row, topic=topic, include_payload=include_payload)


async def replay_dlq_entry(
    session: AsyncSession,
    entry_id: uuid.UUID,
    *,
    api_key_hash: str = "unknown",
    service_name: str = "s1-incident-intake",
) -> dict[str, Any]:
    row = await session.get(IncidentDlq, entry_id)
    if row is None:
        DLQ_REPLAYS_TOTAL.labels(result="not_found").inc()
        raise DlqNotFoundError(f"DLQ entry {entry_id} not found")

    existing_outbox = await session.get(IncidentOutbox, entry_id)
    if existing_outbox is not None:
        DLQ_REPLAYS_TOTAL.labels(result="conflict").inc()
        raise DlqConflictError(f"Outbox row already exists for {entry_id}")

    now = datetime.now(UTC)
    outbox_row = IncidentOutbox(
        id=row.id,
        incident_id=row.incident_id,
        payload=row.payload,
        attempts=0,
        last_error=None,
        published_at=None,
        created_at=now,
    )
    session.add(outbox_row)
    try:
        del_res = await session.execute(delete(IncidentDlq).where(IncidentDlq.id == entry_id))
        if del_res.rowcount == 0:
            await session.rollback()
            DLQ_REPLAYS_TOTAL.labels(result="not_found").inc()
            raise DlqNotFoundError(f"DLQ entry {entry_id} already removed")
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        DLQ_REPLAYS_TOTAL.labels(result="conflict").inc()
        raise DlqConflictError(f"Concurrent replay conflict for {entry_id}") from exc

    await _refresh_gauges(session)
    DLQ_REPLAYS_TOTAL.labels(result="ok").inc()
    DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL.inc()
    logger.info(
        "dlq.replay",
        service=service_name,
        entry_id=str(entry_id),
        dlq_type="outbox",
        outcome="requeued",
        api_key_hash=api_key_hash,
    )
    return {
        "entry_id": entry_id,
        "replayed": True,
        "outcome": "requeued",
        "details": {"new_attempts_reset": True},
        "replayed_at": now,
    }


async def delete_dlq_entry(
    session: AsyncSession,
    entry_id: uuid.UUID,
    *,
    service_name: str = "s1-incident-intake",
) -> None:
    del_res = await session.execute(delete(IncidentDlq).where(IncidentDlq.id == entry_id))
    if del_res.rowcount == 0:
        await session.rollback()
        raise DlqNotFoundError(f"DLQ entry {entry_id} not found")
    await session.commit()
    await _refresh_gauges(session)
    DLQ_DELETES_TOTAL.inc()
    logger.info(
        "dlq.delete",
        service=service_name,
        entry_id=str(entry_id),
        dlq_type="outbox",
    )


async def bulk_replay_dlq(
    session: AsyncSession,
    *,
    dlq_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    error_contains: str | None = None,
    max_entries: int = 50,
    api_key_hash: str = "unknown",
    service_name: str = "s1-incident-intake",
) -> dict[str, Any]:
    now = datetime.now(UTC)
    if dlq_type and dlq_type.strip().lower() == "consumer":
        DLQ_BULK_REPLAYS_TOTAL.labels(result="ok").inc()
        return {
            "matched": 0,
            "replayed": 0,
            "skipped": 0,
            "errors": [],
            "bulk_replayed_at": now,
        }

    conds = _build_filters(since, until, error_contains)
    count_stmt = select(func.count(IncidentDlq.id))
    if conds:
        count_stmt = count_stmt.where(*conds)
    matched = int((await session.scalar(count_stmt)) or 0)
    if matched > max_entries:
        raise BulkReplayLimitError(
            f"Matched {matched} entries which exceeds max_entries={max_entries}"
        )

    items_stmt = select(IncidentDlq).order_by(IncidentDlq.failed_at.asc(), IncidentDlq.id.asc())
    if conds:
        items_stmt = items_stmt.where(*conds)
    rows = list((await session.scalars(items_stmt)).all())
    entry_ids = [r.id for r in rows]

    replayed = 0
    skipped = 0
    errors: list[dict[str, Any]] = []
    for eid in entry_ids:
        try:
            await replay_dlq_entry(
                session,
                eid,
                api_key_hash=api_key_hash,
                service_name=service_name,
            )
            replayed += 1
        except (DlqNotFoundError, DlqConflictError) as exc:
            skipped += 1
            errors.append({"entry_id": eid, "error": str(exc)})
        except Exception as exc:
            await session.rollback()
            skipped += 1
            errors.append({"entry_id": eid, "error": str(exc)})

    result_label = (
        "ok" if skipped == 0 else ("failed" if replayed == 0 and skipped > 0 else "partial")
    )
    DLQ_BULK_REPLAYS_TOTAL.labels(result=result_label).inc()
    logger.info(
        "dlq.bulk_replay",
        service=service_name,
        matched=matched,
        replayed=replayed,
        skipped=skipped,
        max_entries=max_entries,
        error_count=len(errors),
    )
    return {
        "matched": matched,
        "replayed": replayed,
        "skipped": skipped,
        "errors": errors,
        "bulk_replayed_at": now,
    }
