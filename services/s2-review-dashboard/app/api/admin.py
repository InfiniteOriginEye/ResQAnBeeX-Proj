"""Admin endpoints for S2 SLA stats and historical backfill."""

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, Request

from app.api.auth import verify_api_key
from app.schemas import BackfillResponse, SlaStatsResponse
from app.service import backfill_historical_reviews, compute_sla_stats

router = APIRouter(prefix="/api/v1/admin/review", tags=["review-admin"])


@router.get(
    "/sla-stats",
    response_model=SlaStatsResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ)),
    ],
)
async def get_sla_stats(request: Request) -> SlaStatsResponse:
    async with request.app.state.session_factory() as session:
        return await compute_sla_stats(session)


@router.post(
    "/backfill",
    response_model=BackfillResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def post_backfill(request: Request) -> BackfillResponse:
    settings = request.app.state.settings
    async with request.app.state.session_factory() as session:
        stats = await backfill_historical_reviews(
            session,
            s9_client=request.app.state.s9_client,
            s1_client=request.app.state.s1_client,
            sla_seconds=settings.sla_seconds,
            historical_cutoff_seconds=settings.historical_cutoff_seconds,
            publish_topic=settings.kafka_publish_topic,
        )
    return BackfillResponse(**stats)
