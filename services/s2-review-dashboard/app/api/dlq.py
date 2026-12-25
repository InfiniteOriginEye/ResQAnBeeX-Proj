"""Phase 16-compatible DLQ admin endpoints for S2 (/api/v1/admin/dlq)."""

import json
import uuid
from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, func, select

from app.api.auth import verify_api_key
from app.models import ConsumerDlq, ReviewDlq, ReviewOutbox
from app.schemas import (
    DlqDeleteResponse,
    DlqEntryOut,
    DlqListResponse,
    DlqListSummary,
    ReplayResponse,
)

router = APIRouter(prefix="/api/v1/admin/dlq", tags=["dlq-admin"])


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
        outbox_rows = list(
            (await session.scalars(select(ReviewDlq).order_by(ReviewDlq.failed_at.desc()))).all()
        )
        consumer_rows = list(
            (
                await session.scalars(select(ConsumerDlq).order_by(ConsumerDlq.failed_at.desc()))
            ).all()
        )
        outbox_cnt = int((await session.scalar(select(func.count(ReviewDlq.id)))) or 0)
        consumer_cnt = int((await session.scalar(select(func.count(ConsumerDlq.id)))) or 0)

    items = [
        DlqEntryOut(
            id=r.id,
            dlq_type="outbox",
            failed_at=r.failed_at,
            created_at=r.created_at,
            attempts=r.attempts,
            last_error=r.last_error,
            incident_id=r.incident_id,
            topic=r.topic,
            payload_preview=json.dumps(r.payload, default=str)[:2000],
        )
        for r in outbox_rows
    ] + [
        DlqEntryOut(
            id=r.id,
            dlq_type="consumer",
            failed_at=r.failed_at,
            created_at=r.created_at,
            attempts=r.attempts,
            last_error=r.last_error,
            source_topic=r.source_topic,
            source_bus=r.source_bus,
            raw_message_preview=r.raw_message[:2000],
        )
        for r in consumer_rows
    ]
    items.sort(key=lambda x: x.failed_at, reverse=True)
    sliced = items[offset : offset + limit]
    return DlqListResponse(
        items=sliced,
        total=len(items),
        limit=limit,
        offset=offset,
        summary=DlqListSummary(outbox_count=outbox_cnt, consumer_count=consumer_cnt),
    )


@router.post(
    "/{entry_id}/replay",
    response_model=ReplayResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def replay_dlq(request: Request, entry_id: uuid.UUID) -> ReplayResponse:
    now = datetime.now(UTC)
    async with request.app.state.session_factory() as session:
        row = await session.get(ReviewDlq, entry_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Outbox DLQ entry not found")
        session.add(
            ReviewOutbox(
                id=uuid.uuid4(),
                review_request_id=row.review_request_id,
                incident_id=row.incident_id,
                topic=row.topic,
                payload=row.payload,
                attempts=0,
                created_at=now,
            )
        )
        await session.execute(delete(ReviewDlq).where(ReviewDlq.id == entry_id))
        await session.commit()
    return ReplayResponse(entry_id=entry_id, replayed=True, outcome="requeued", replayed_at=now)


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
        r1 = await session.execute(delete(ReviewDlq).where(ReviewDlq.id == entry_id))
        r2 = await session.execute(delete(ConsumerDlq).where(ConsumerDlq.id == entry_id))
        if (r1.rowcount or 0) + (r2.rowcount or 0) == 0:
            await session.rollback()
            raise HTTPException(status_code=404, detail="DLQ entry not found")
        await session.commit()
    return DlqDeleteResponse(deleted=True, entry_id=entry_id)
