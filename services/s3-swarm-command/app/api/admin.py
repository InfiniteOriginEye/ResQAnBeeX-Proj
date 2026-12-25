"""Authenticated admin endpoints for S3 Swarm Command (manual sweep trigger)."""

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, Request

from app.api.auth import verify_api_key
from app.metrics import TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL
from app.schemas import BaseConfigOut, BasesConfigOut, SweepResponse
from app.sweeper import sweep_once_detailed

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get(
    "/config",
    response_model=BasesConfigOut,
    dependencies=[Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ))],
)
async def get_config(request: Request) -> BasesConfigOut:
    """Open canonical view of static base capacities loaded from bases.yaml."""
    registry = request.app.state.fleet_registry
    bases = [
        BaseConfigOut(
            base_id=base.id,
            base_name=base.name,
            latitude=base.latitude,
            longitude=base.longitude,
            fleet=base.fleet,
        )
        for base in registry.all_bases()
    ]
    return BasesConfigOut(bases=bases, source="bases.yaml", config_version="1.0")


@router.post(
    "/sweep",
    response_model=SweepResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def manual_sweep(request: Request) -> SweepResponse:
    result = await sweep_once_detailed(
        session_factory=request.app.state.session_factory,
        registry=request.app.state.fleet_registry,
        settings=request.app.state.settings,
        update_health_state=False,
    )
    TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL.inc()
    return SweepResponse(**result)
