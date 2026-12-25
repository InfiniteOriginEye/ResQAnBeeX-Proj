"""Authenticated S10 admin endpoints (/api/v1/admin/rollup/refresh)."""

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.auth import verify_api_key
from app.schemas import RollupRefreshResponse
from app.service import run_manual_rollup_refresh

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.post(
    "/rollup/refresh",
    response_model=RollupRefreshResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def refresh_rollups(request: Request) -> RollupRefreshResponse:
    settings = request.app.state.settings
    try:
        rows_rebuilt, refreshed_at = await run_manual_rollup_refresh(
            request.app.state.session_factory,
            settings.rollup_lookback_days,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Rollup refresh failed: {exc}",
        ) from exc
    return RollupRefreshResponse(
        refreshed=True,
        rows_rebuilt=rows_rebuilt,
        refreshed_at=refreshed_at,
    )
