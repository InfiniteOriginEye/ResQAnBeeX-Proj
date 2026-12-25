"""Authenticated DLQ admin endpoints for S9 AI/ML Triage (/api/v1/admin/dlq).

Rate limits (per X-API-Key):
  - POST /{entry_id}/replay: 10/minute
  - POST /bulk-replay: 3/minute
"""

import uuid
from datetime import datetime

import structlog
from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter

from app.api.auth import api_key_rate_limit_key, verify_api_key
from app.dlq import (
    BulkReplayLimitError,
    DlqConflictError,
    DlqNotFoundError,
    bulk_replay_dlq,
    delete_dlq_entry,
    get_dlq,
    list_dlq,
    replay_dlq_entry,
)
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
        source_service: str | None = Query(default=None),
        _key_hash: str = Depends(verify_api_key),
    ) -> DlqListResponse:
        _ = source_service
        settings = request.app.state.settings
        if limit > settings.dlq_bulk_max:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"limit cannot exceed {settings.dlq_bulk_max}",
            )
        async with request.app.state.session_factory() as session:
            items, total, outbox_count = await list_dlq(
                session,
                topic=settings.kafka_publish_topic,
                dlq_type=dlq_type,
                since=since,
                until=until,
                error_contains=error_contains,
                limit=limit,
                offset=offset,
            )
        logger.info(
            "dlq.list",
            service=settings.service_name,
            limit=limit,
            offset=offset,
            dlq_type=dlq_type,
            total_returned=len(items),
        )
        return DlqListResponse(
            items=items,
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
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"max_entries cannot exceed {settings.dlq_bulk_max}",
            )
        async with request.app.state.session_factory() as session:
            try:
                res = await bulk_replay_dlq(
                    session,
                    dlq_type=body.dlq_type,
                    since=body.since,
                    until=body.until,
                    error_contains=body.error_contains,
                    max_entries=body.max_entries,
                    api_key_hash=key_hash,
                    service_name=settings.service_name,
                )
            except BulkReplayLimitError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
        return BulkReplayResponse(
            matched=res["matched"],
            replayed=res["replayed"],
            skipped=res["skipped"],
            errors=[BulkReplayError(**e) for e in res["errors"]],
            bulk_replayed_at=res["bulk_replayed_at"],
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
        settings = request.app.state.settings
        async with request.app.state.session_factory() as session:
            entry = await get_dlq(
                session,
                entry_id,
                topic=settings.kafka_publish_topic,
                include_payload=include_payload,
            )
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="DLQ entry not found",
            )
        logger.info(
            "dlq.inspect",
            service=settings.service_name,
            entry_id=str(entry_id),
            dlq_type=entry.dlq_type,
        )
        return entry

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
            try:
                res = await replay_dlq_entry(
                    session,
                    entry_id,
                    api_key_hash=key_hash,
                    service_name=settings.service_name,
                )
            except DlqNotFoundError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=str(exc),
                ) from exc
            except DlqConflictError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=str(exc),
                ) from exc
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
        settings = request.app.state.settings
        async with request.app.state.session_factory() as session:
            try:
                await delete_dlq_entry(session, entry_id, service_name=settings.service_name)
            except DlqNotFoundError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=str(exc),
                ) from exc
        return DlqDeleteResponse(deleted=True, entry_id=entry_id)

    return router
