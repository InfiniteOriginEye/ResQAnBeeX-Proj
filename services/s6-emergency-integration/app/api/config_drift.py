"""Config drift admin endpoints for S6 (/api/v1/admin/config-drift)."""

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.auth import verify_api_key
from app.config_drift import check_config_drift, get_current_drift_report
from app.schemas import ConfigDriftReport

router = APIRouter(prefix="/api/v1/admin/config-drift", tags=["config-drift"])


@router.get(
    "",
    response_model=ConfigDriftReport,
    dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
)
async def get_config_drift() -> ConfigDriftReport:
    """Open read-only view of the latest S3<->S6 static capacity drift report."""
    return get_current_drift_report()


@router.post(
    "/check",
    response_model=ConfigDriftReport,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def trigger_config_drift_check(request: Request) -> ConfigDriftReport:
    """Trigger an immediate S3<->S6 config drift check (requires X-API-Key)."""
    report = await check_config_drift(
        s3_client=request.app.state.s3_client,
        session_factory=request.app.state.session_factory,
    )
    if report.last_check_result == "fetch_error":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to fetch config from S3",
        )
    return report
