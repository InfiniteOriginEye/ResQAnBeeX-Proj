"""Authenticated webhook subscription CRUD endpoints (/api/v1/subscriptions)."""

import uuid
from datetime import UTC, datetime

import structlog
from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from sqlalchemy import func, select, update

from app.api.auth import api_key_rate_limit_key, verify_api_key
from app.metrics import ACTIVE_SUBSCRIPTIONS_GAUGE
from app.models import NotificationDelivery, WebhookSubscription
from app.schemas import (
    SubscriptionCreate,
    SubscriptionDeleteResponse,
    SubscriptionListResponse,
    SubscriptionOut,
    SubscriptionUpdate,
)

logger = structlog.get_logger(__name__)


async def _refresh_sub_gauges(session) -> None:
    en_true = await session.scalar(
        select(func.count(WebhookSubscription.id)).where(WebhookSubscription.enabled.is_(True))
    )
    en_false = await session.scalar(
        select(func.count(WebhookSubscription.id)).where(WebhookSubscription.enabled.is_(False))
    )
    ACTIVE_SUBSCRIPTIONS_GAUGE.labels(enabled="true").set(int(en_true or 0))
    ACTIVE_SUBSCRIPTIONS_GAUGE.labels(enabled="false").set(int(en_false or 0))


def create_subscriptions_router(limiter: Limiter) -> APIRouter:
    router = APIRouter(prefix="/api/v1/subscriptions", tags=["subscriptions"])

    @router.post(
        "",
        response_model=SubscriptionOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    @limiter.limit("20/minute", key_func=api_key_rate_limit_key)
    async def create_subscription(
        request: Request,
        body: SubscriptionCreate,
        _key_hash: str = Depends(verify_api_key),
    ) -> SubscriptionOut:
        settings = request.app.state.settings
        async with request.app.state.session_factory() as session:
            count = int((await session.scalar(select(func.count(WebhookSubscription.id)))) or 0)
            if count >= settings.max_subscriptions:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Max subscriptions limit reached ({settings.max_subscriptions})",
                )
            now = datetime.now(UTC)
            sub = WebhookSubscription(
                id=uuid.uuid4(),
                name=body.name,
                url=body.url,
                secret=body.secret or uuid.uuid4().hex,
                event_types=body.event_types,
                enabled=body.enabled,
                created_at=now,
                updated_at=now,
            )
            session.add(sub)
            await session.commit()
            await session.refresh(sub)
            await _refresh_sub_gauges(session)
        logger.info("s8.subscription.created", id=str(sub.id), name=sub.name, enabled=sub.enabled)
        return SubscriptionOut.model_validate(sub)

    @router.get(
        "",
        response_model=SubscriptionListResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
    )
    async def list_subscriptions(
        request: Request,
        enabled: bool | None = Query(default=None),
        _key_hash: str = Depends(verify_api_key),
    ) -> SubscriptionListResponse:
        async with request.app.state.session_factory() as session:
            stmt = select(WebhookSubscription).order_by(
                WebhookSubscription.created_at.desc(), WebhookSubscription.id.desc()
            )
            if enabled is not None:
                stmt = stmt.where(WebhookSubscription.enabled.is_(enabled))
            rows = list((await session.scalars(stmt)).all())
        return SubscriptionListResponse(
            items=[SubscriptionOut.model_validate(r) for r in rows],
            total=len(rows),
        )

    @router.get(
        "/{sub_id}",
        response_model=SubscriptionOut,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
    )
    async def get_subscription(
        request: Request,
        sub_id: uuid.UUID,
        _key_hash: str = Depends(verify_api_key),
    ) -> SubscriptionOut:
        async with request.app.state.session_factory() as session:
            sub = await session.get(WebhookSubscription, sub_id)
        if sub is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found"
            )
        return SubscriptionOut.model_validate(sub)

    @router.patch(
        "/{sub_id}",
        response_model=SubscriptionOut,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    @limiter.limit("20/minute", key_func=api_key_rate_limit_key)
    async def update_subscription(
        request: Request,
        sub_id: uuid.UUID,
        body: SubscriptionUpdate,
        _key_hash: str = Depends(verify_api_key),
    ) -> SubscriptionOut:
        async with request.app.state.session_factory() as session:
            sub = await session.get(WebhookSubscription, sub_id)
            if sub is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found"
                )
            if body.name is not None:
                sub.name = body.name
            if body.url is not None:
                sub.url = body.url
            if body.event_types is not None:
                sub.event_types = body.event_types
            if body.enabled is not None:
                sub.enabled = body.enabled
            sub.updated_at = datetime.now(UTC)
            await session.commit()
            await session.refresh(sub)
            await _refresh_sub_gauges(session)
        return SubscriptionOut.model_validate(sub)

    @router.delete(
        "/{sub_id}",
        response_model=SubscriptionDeleteResponse,
        dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE))],
    )
    @limiter.limit("20/minute", key_func=api_key_rate_limit_key)
    async def delete_subscription(
        request: Request,
        sub_id: uuid.UUID,
        _key_hash: str = Depends(verify_api_key),
    ) -> SubscriptionDeleteResponse:
        now = datetime.now(UTC)
        async with request.app.state.session_factory() as session:
            sub = await session.get(WebhookSubscription, sub_id)
            if sub is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found"
                )
            # Preserve delivery history for audit; mark any pending deliveries as failed.
            await session.execute(
                update(NotificationDelivery)
                .where(
                    NotificationDelivery.subscription_id == sub_id,
                    NotificationDelivery.status == "pending",
                )
                .values(
                    status="failed",
                    last_error="subscription deleted",
                    next_retry_at=None,
                    last_attempt_at=now,
                )
            )
            await session.delete(sub)
            await session.commit()
            await _refresh_sub_gauges(session)
        logger.info("s8.subscription.deleted", id=str(sub_id))
        return SubscriptionDeleteResponse(deleted=True, id=sub_id)

    return router
