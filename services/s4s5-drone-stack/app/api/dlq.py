"""Phase 16-compatible consumer DLQ admin endpoints for S4/S5 (/api/v1/admin/dlq)."""

import uuid
from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, func, select

from app.api.auth import verify_api_key
from app.consumers.base import handle_raw_event
from app.models import ConsumerDlq
from app.schemas import (
    DlqDeleteResponse,
    DlqEntryOut,
    DlqListResponse,
    DlqListSummary,
    ReplayResponse,
)
from app.service import process_bus_event

router = APIRouter(prefix="/api/v1/admin/dlq", tags=["dlq-admin"])


def _to_out(row: ConsumerDlq) -> DlqEntryOut:
    return DlqEntryOut(
        id=row.id,
        dlq_type="consumer",
        failed_at=row.failed_at,
        created_at=row.created_at,
        attempts=row.attempts,
        last_error=row.last_error,
        source_topic=row.source_topic,
        source_bus=row.source_bus,
        raw_message_preview=row.raw_message[:2000],
    )


@router.get(
    "",
    response_model=DlqListResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ)),
    ],
)
async def list_dlq(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DlqListResponse:
    async with request.app.state.session_factory() as session:
        total = int((await session.scalar(select(func.count(ConsumerDlq.id)))) or 0)
        rows = list(
            (
                await session.scalars(
                    select(ConsumerDlq)
                    .order_by(ConsumerDlq.failed_at.desc(), ConsumerDlq.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).all()
        )
    return DlqListResponse(
        items=[_to_out(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        summary=DlqListSummary(outbox_count=0, consumer_count=total),
    )


@router.get(
    "/{entry_id}",
    response_model=DlqEntryOut,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ)),
    ],
)
async def inspect_dlq(request: Request, entry_id: uuid.UUID) -> DlqEntryOut:
    async with request.app.state.session_factory() as session:
        row = await session.get(ConsumerDlq, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="DLQ entry not found")
    return _to_out(row)


@router.post(
    "/{entry_id}/replay",
    response_model=ReplayResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def replay_dlq(request: Request, entry_id: uuid.UUID) -> ReplayResponse:
    sf = request.app.state.session_factory
    settings = request.app.state.settings
    now = datetime.now(UTC)
    async with sf() as session:
        row = await session.get(ConsumerDlq, entry_id)
        if row is None:
            raise HTTPException(status_code=404, detail="DLQ entry not found")

        failed_reason: str | None = None

        async def _capture_err(_bus, _topic, _raw, err):
            nonlocal failed_reason
            failed_reason = err

        async def _on_event(ev_type, payload, bus):
            async with sf() as inner:
                await process_bus_event(
                    ev_type,
                    payload,
                    inner,
                    bus=bus,
                    publisher=request.app.state.publisher,
                    s3_client=request.app.state.s3_client,
                    progress_topic=settings.kafka_publish_topic_progress,
                    auto_complete_on_arrival=settings.auto_complete_on_arrival,
                    throttle_seconds=settings.progress_throttle_seconds,
                )

        await handle_raw_event(
            row.raw_message.encode("utf-8"),
            event_type=row.source_topic,
            bus=row.source_bus,
            on_event=_on_event,
            dlq_sink=_capture_err,
        )
        if failed_reason is not None:
            row.attempts += 1
            row.last_error = failed_reason
            row.failed_at = now
            await session.commit()
            return ReplayResponse(
                entry_id=entry_id,
                replayed=False,
                outcome="failed",
                details={"error": failed_reason},
                replayed_at=now,
            )

        await session.execute(delete(ConsumerDlq).where(ConsumerDlq.id == entry_id))
        await session.commit()
        return ReplayResponse(
            entry_id=entry_id,
            replayed=True,
            outcome="reprocessed",
            details={"reprocessed_at": now.isoformat()},
            replayed_at=now,
        )


@router.delete(
    "/{entry_id}",
    response_model=DlqDeleteResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def delete_dlq(request: Request, entry_id: uuid.UUID) -> DlqDeleteResponse:
    async with request.app.state.session_factory() as session:
        res = await session.execute(delete(ConsumerDlq).where(ConsumerDlq.id == entry_id))
        if res.rowcount == 0:
            await session.rollback()
            raise HTTPException(status_code=404, detail="DLQ entry not found")
        await session.commit()
    return DlqDeleteResponse(deleted=True, entry_id=entry_id)
