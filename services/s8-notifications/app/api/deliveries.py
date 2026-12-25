"""Delivery history inspection and manual retry endpoints (/api/v1/deliveries)."""

import uuid
from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from sqlalchemy import delete, func, select

from app.api.auth import api_key_rate_limit_key, verify_api_key
from app.models import NotificationDelivery, NotificationDlq
from app.schemas import (
    DeliveryListResponse,
    DeliveryOut,
    DeliveryRetryResponse,
    DeliverySummary,
)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def create_deliveries_router(limiter: Limiter) -> APIRouter:
    router = APIRouter(prefix="/api/v1/deliveries", tags=["deliveries"])

    @router.get(
        "",
        response_model=DeliveryListResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
    )
    async def list_deliveries(
        request: Request,
        subscription_id: uuid.UUID | None = Query(default=None),
        event_id: uuid.UUID | None = Query(default=None),
        event_type: str | None = Query(default=None),
        status_filter: str | None = Query(default=None, alias="status"),
        since: datetime | None = Query(default=None),
        until: datetime | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> DeliveryListResponse:
        async with request.app.state.session_factory() as session:
            pending_cnt = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDelivery.id)).where(
                            NotificationDelivery.status == "pending"
                        )
                    )
                )
                or 0
            )
            delivered_cnt = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDelivery.id)).where(
                            NotificationDelivery.status == "delivered"
                        )
                    )
                )
                or 0
            )
            failed_cnt = int(
                (
                    await session.scalar(
                        select(func.count(NotificationDelivery.id)).where(
                            NotificationDelivery.status == "failed"
                        )
                    )
                )
                or 0
            )
            dlq_cnt = int((await session.scalar(select(func.count(NotificationDlq.id)))) or 0)

            summary = DeliverySummary(
                pending=pending_cnt,
                delivered=delivered_cnt,
                failed=failed_cnt,
                dlq=dlq_cnt,
            )

            since_utc = _utc(since)
            until_utc = _utc(until)

            if status_filter == "dlq":
                dlq_conds = []
                if subscription_id is not None:
                    dlq_conds.append(NotificationDlq.subscription_id == subscription_id)
                if event_id is not None:
                    dlq_conds.append(NotificationDlq.event_id == event_id)
                if event_type:
                    dlq_conds.append(NotificationDlq.event_type == event_type)
                if since_utc is not None:
                    dlq_conds.append(NotificationDlq.created_at >= since_utc)
                if until_utc is not None:
                    dlq_conds.append(NotificationDlq.created_at <= until_utc)
                cnt_stmt = select(func.count(NotificationDlq.id))
                items_stmt = (
                    select(NotificationDlq)
                    .order_by(NotificationDlq.created_at.desc(), NotificationDlq.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
                if dlq_conds:
                    cnt_stmt = cnt_stmt.where(*dlq_conds)
                    items_stmt = items_stmt.where(*dlq_conds)
                total = int((await session.scalar(cnt_stmt)) or 0)
                rows = list((await session.scalars(items_stmt)).all())
                return DeliveryListResponse(
                    items=[DeliveryOut.model_validate(r) for r in rows],
                    total=total,
                    limit=limit,
                    offset=offset,
                    summary=summary,
                )

            conds = []
            if subscription_id is not None:
                conds.append(NotificationDelivery.subscription_id == subscription_id)
            if event_id is not None:
                conds.append(NotificationDelivery.event_id == event_id)
            if event_type:
                conds.append(NotificationDelivery.event_type == event_type)
            if status_filter:
                conds.append(NotificationDelivery.status == status_filter)
            if since_utc is not None:
                conds.append(NotificationDelivery.created_at >= since_utc)
            if until_utc is not None:
                conds.append(NotificationDelivery.created_at <= until_utc)

            cnt_stmt = select(func.count(NotificationDelivery.id))
            items_stmt = (
                select(NotificationDelivery)
                .order_by(NotificationDelivery.created_at.desc(), NotificationDelivery.id.desc())
                .offset(offset)
                .limit(limit)
            )
            if conds:
                cnt_stmt = cnt_stmt.where(*conds)
                items_stmt = items_stmt.where(*conds)
            total = int((await session.scalar(cnt_stmt)) or 0)
            rows = list((await session.scalars(items_stmt)).all())
            return DeliveryListResponse(
                items=[DeliveryOut.model_validate(r) for r in rows],
                total=total,
                limit=limit,
                offset=offset,
                summary=summary,
            )

    @router.get(
        "/{delivery_id}",
        response_model=DeliveryOut,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
    )
    async def get_delivery(request: Request, delivery_id: uuid.UUID) -> DeliveryOut:
        async with request.app.state.session_factory() as session:
            row = await session.get(NotificationDelivery, delivery_id)
            if row is None:
                row = await session.get(NotificationDlq, delivery_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")
        return DeliveryOut.model_validate(row)

    @router.post(
        "/{delivery_id}/retry",
        response_model=DeliveryRetryResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    @limiter.limit("60/minute", key_func=api_key_rate_limit_key)
    async def retry_delivery(
        request: Request,
        delivery_id: uuid.UUID,
        _key_hash: str = Depends(verify_api_key),
    ) -> DeliveryRetryResponse:
        now = datetime.now(UTC)
        async with request.app.state.session_factory() as session:
            row = await session.get(NotificationDelivery, delivery_id)
            if row is not None:
                if row.status == "delivered":
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Delivery already succeeded",
                    )
                if row.status == "pending":
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Delivery is already queued",
                    )
                row.next_retry_at = now
                await session.commit()
                return DeliveryRetryResponse(
                    delivery_id=delivery_id,
                    queued_for_retry=True,
                    next_attempt_at=now,
                )

            dlq_row = await session.get(NotificationDlq, delivery_id)
            if dlq_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found"
                )

            session.add(
                NotificationDelivery(
                    id=dlq_row.id,
                    subscription_id=dlq_row.subscription_id,
                    event_id=dlq_row.event_id,
                    event_type=dlq_row.event_type,
                    payload=dlq_row.payload,
                    payload_raw=dlq_row.payload_raw,
                    url=dlq_row.url,
                    status="pending",
                    attempts=0,
                    next_retry_at=now,
                    created_at=dlq_row.created_at,
                )
            )
            await session.execute(delete(NotificationDlq).where(NotificationDlq.id == delivery_id))
            await session.commit()
            return DeliveryRetryResponse(
                delivery_id=delivery_id,
                queued_for_retry=True,
                next_attempt_at=now,
            )

    return router
