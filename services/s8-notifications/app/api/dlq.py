"""Phase 16-compatible DLQ admin endpoints for S8 Notification Service (/api/v1/admin/dlq)."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from slowapi import Limiter
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.api.auth import api_key_rate_limit_key, verify_api_key
from app.metrics import (
    DLQ_BULK_REPLAYS_TOTAL,
    DLQ_DELETES_TOTAL,
    DLQ_DEPTH_GAUGE,
    DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL,
    DLQ_REPLAYS_TOTAL,
)
from app.models import NotificationDelivery, NotificationDlq
from app.schemas import (
    BulkReplayError,
    BulkReplayRequest,
    BulkReplayResponse,
    DlqDeleteResponse,
    DlqEntryOut,
    DlqListResponse,
    DlqListSummary,
    ReplayResponse,
)

logger = structlog.get_logger(__name__)

PREVIEW_LIMIT = 2000
FULL_PAYLOAD_LIMIT = 20_000


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _to_entry_out(row: NotificationDlq, *, include_payload: bool = False) -> DlqEntryOut:
    raw = row.payload_raw or json.dumps(row.payload, separators=(",", ":"), default=str)
    size_bytes = len(raw.encode("utf-8"))
    err = None
    if include_payload:
        if len(raw) > FULL_PAYLOAD_LIMIT:
            preview = None
            err = f"payload exceeds {FULL_PAYLOAD_LIMIT} chars limit"
        else:
            preview = raw
    else:
        preview = raw[:PREVIEW_LIMIT]
    return DlqEntryOut(
        id=row.id,
        dlq_type="outbox",
        failed_at=row.moved_to_dlq_at,
        created_at=row.created_at,
        attempts=row.attempts,
        last_error=row.last_error,
        mission_id=row.event_id,
        topic=row.event_type,
        payload_preview=preview,
        payload_full_size_bytes=size_bytes,
        error=err,
    )


def _filters(since: datetime | None, until: datetime | None, error_contains: str | None):
    conds: list[Any] = []
    if _utc(since) is not None:
        conds.append(NotificationDlq.moved_to_dlq_at >= _utc(since))
    if _utc(until) is not None:
        conds.append(NotificationDlq.moved_to_dlq_at <= _utc(until))
    if error_contains:
        conds.append(
            func.lower(func.coalesce(NotificationDlq.last_error, "")).contains(
                error_contains.lower()
            )
        )
    return conds


async def _replay_one(session, entry_id: uuid.UUID, key_hash: str, service_name: str) -> dict:
    row = await session.get(NotificationDlq, entry_id)
    if row is None:
        DLQ_REPLAYS_TOTAL.labels(result="not_found").inc()
        raise HTTPException(status_code=404, detail="DLQ entry not found")
    if await session.get(NotificationDelivery, entry_id) is not None:
        DLQ_REPLAYS_TOTAL.labels(result="conflict").inc()
        raise HTTPException(status_code=409, detail="Delivery already exists")

    now = datetime.now(UTC)
    session.add(
        NotificationDelivery(
            id=row.id,
            subscription_id=row.subscription_id,
            event_id=row.event_id,
            event_type=row.event_type,
            payload=row.payload,
            payload_raw=row.payload_raw,
            url=row.url,
            status="pending",
            attempts=0,
            next_retry_at=now,
            created_at=row.created_at,
        )
    )
    try:
        del_res = await session.execute(
            delete(NotificationDlq).where(NotificationDlq.id == entry_id)
        )
        if del_res.rowcount == 0:
            await session.rollback()
            DLQ_REPLAYS_TOTAL.labels(result="not_found").inc()
            raise HTTPException(status_code=404, detail="DLQ entry already removed")
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        DLQ_REPLAYS_TOTAL.labels(result="conflict").inc()
        raise HTTPException(status_code=409, detail="Concurrent replay conflict") from exc

    dlq_cnt = int((await session.scalar(select(func.count(NotificationDlq.id)))) or 0)
    DLQ_DEPTH_GAUGE.set(dlq_cnt)
    DLQ_REPLAYS_TOTAL.labels(result="ok").inc()
    DLQ_REPLAY_ENTRIES_REPROCESSED_TOTAL.inc()
    logger.info(
        "dlq.replay",
        service=service_name,
        entry_id=str(entry_id),
        dlq_type="outbox",
        outcome="requeued",
        api_key_hash=key_hash,
    )
    return {
        "entry_id": entry_id,
        "replayed": True,
        "outcome": "requeued",
        "details": {"new_attempts_reset": True},
        "replayed_at": now,
    }


def create_dlq_admin_router(limiter: Limiter) -> APIRouter:
    router = APIRouter(prefix="/api/v1/admin/dlq", tags=["dlq-admin"])

    @router.get(
        "",
        response_model=DlqListResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
    )
    async def list_dlq_endpoint(
        request: Request,
        limit: int = Query(default=50, ge=1),
        offset: int = Query(default=0, ge=0),
        dlq_type: str | None = Query(default=None),
        since: datetime | None = Query(default=None),
        until: datetime | None = Query(default=None),
        error_contains: str | None = Query(default=None),
        _key_hash: str = Depends(verify_api_key),
    ) -> DlqListResponse:
        settings = request.app.state.settings
        if limit > settings.dlq_bulk_max:
            raise HTTPException(
                status_code=422, detail=f"limit cannot exceed {settings.dlq_bulk_max}"
            )
        async with request.app.state.session_factory() as session:
            outbox_count = int((await session.scalar(select(func.count(NotificationDlq.id)))) or 0)
            if dlq_type and dlq_type.strip().lower() == "consumer":
                return DlqListResponse(
                    items=[],
                    total=0,
                    limit=limit,
                    offset=offset,
                    summary=DlqListSummary(outbox_count=outbox_count, consumer_count=0),
                )
            conds = _filters(since, until, error_contains)
            cnt_stmt = select(func.count(NotificationDlq.id))
            items_stmt = (
                select(NotificationDlq)
                .order_by(NotificationDlq.moved_to_dlq_at.desc(), NotificationDlq.id.desc())
                .offset(offset)
                .limit(limit)
            )
            if conds:
                cnt_stmt = cnt_stmt.where(*conds)
                items_stmt = items_stmt.where(*conds)
            total = int((await session.scalar(cnt_stmt)) or 0)
            rows = list((await session.scalars(items_stmt)).all())
        return DlqListResponse(
            items=[_to_entry_out(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
            summary=DlqListSummary(outbox_count=outbox_count, consumer_count=0),
        )

    @router.post(
        "/bulk-replay",
        response_model=BulkReplayResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    @limiter.limit("3/minute", key_func=api_key_rate_limit_key)
    async def bulk_replay_endpoint(
        request: Request,
        body: BulkReplayRequest,
        key_hash: str = Depends(verify_api_key),
    ) -> BulkReplayResponse:
        settings = request.app.state.settings
        if body.max_entries > settings.dlq_bulk_max:
            raise HTTPException(
                status_code=422, detail=f"max_entries cannot exceed {settings.dlq_bulk_max}"
            )
        now = datetime.now(UTC)
        if body.dlq_type and body.dlq_type.strip().lower() == "consumer":
            DLQ_BULK_REPLAYS_TOTAL.labels(result="ok").inc()
            return BulkReplayResponse(
                matched=0, replayed=0, skipped=0, errors=[], bulk_replayed_at=now
            )
        async with request.app.state.session_factory() as session:
            conds = _filters(body.since, body.until, body.error_contains)
            cnt_stmt = select(func.count(NotificationDlq.id))
            if conds:
                cnt_stmt = cnt_stmt.where(*conds)
            matched = int((await session.scalar(cnt_stmt)) or 0)
            if matched > body.max_entries:
                raise HTTPException(
                    status_code=422,
                    detail=f"Matched {matched} entries > max_entries={body.max_entries}",
                )
            items_stmt = select(NotificationDlq).order_by(
                NotificationDlq.moved_to_dlq_at.asc(), NotificationDlq.id.asc()
            )
            if conds:
                items_stmt = items_stmt.where(*conds)
            ids = [r.id for r in (await session.scalars(items_stmt)).all()]
            replayed = 0
            skipped = 0
            errors: list[BulkReplayError] = []
            for eid in ids:
                try:
                    await _replay_one(session, eid, key_hash, settings.service_name)
                    replayed += 1
                except HTTPException as exc:
                    skipped += 1
                    errors.append(BulkReplayError(entry_id=eid, error=str(exc.detail)))
        label = "ok" if skipped == 0 else ("failed" if replayed == 0 else "partial")
        DLQ_BULK_REPLAYS_TOTAL.labels(result=label).inc()
        return BulkReplayResponse(
            matched=matched,
            replayed=replayed,
            skipped=skipped,
            errors=errors,
            bulk_replayed_at=now,
        )

    @router.get(
        "/{entry_id}",
        response_model=DlqEntryOut,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
    )
    async def inspect_dlq_endpoint(
        request: Request,
        entry_id: uuid.UUID,
        include_payload: bool = Query(default=False),
        _key_hash: str = Depends(verify_api_key),
    ) -> DlqEntryOut:
        async with request.app.state.session_factory() as session:
            row = await session.get(NotificationDlq, entry_id)
        if row is None:
            raise HTTPException(status_code=404, detail="DLQ entry not found")
        return _to_entry_out(row, include_payload=include_payload)

    @router.post(
        "/{entry_id}/replay",
        response_model=ReplayResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    @limiter.limit("10/minute", key_func=api_key_rate_limit_key)
    async def replay_dlq_endpoint(
        request: Request,
        entry_id: uuid.UUID,
        key_hash: str = Depends(verify_api_key),
    ) -> ReplayResponse:
        settings = request.app.state.settings
        async with request.app.state.session_factory() as session:
            res = await _replay_one(session, entry_id, key_hash, settings.service_name)
        return ReplayResponse(**res)

    @router.delete(
        "/{entry_id}",
        response_model=DlqDeleteResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    async def delete_dlq_endpoint(
        request: Request,
        entry_id: uuid.UUID,
        _key_hash: str = Depends(verify_api_key),
    ) -> DlqDeleteResponse:
        async with request.app.state.session_factory() as session:
            del_res = await session.execute(
                delete(NotificationDlq).where(NotificationDlq.id == entry_id)
            )
            if del_res.rowcount == 0:
                await session.rollback()
                raise HTTPException(status_code=404, detail="DLQ entry not found")
            await session.commit()
            dlq_cnt = int((await session.scalar(select(func.count(NotificationDlq.id)))) or 0)
            DLQ_DEPTH_GAUGE.set(dlq_cnt)
        DLQ_DELETES_TOTAL.inc()
        return DlqDeleteResponse(deleted=True, entry_id=entry_id)

    return router
