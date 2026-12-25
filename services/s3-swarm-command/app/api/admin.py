"""Authenticated admin endpoints for S3 Swarm Command (manual sweep trigger)."""

from fastapi import APIRouter, Depends, Request

from app.api.auth import verify_api_key
from app.metrics import TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL
from app.schemas import SweepResponse
from app.sweeper import sweep_once_detailed

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.post("/sweep", response_model=SweepResponse, dependencies=[Depends(verify_api_key)])
async def manual_sweep(request: Request) -> SweepResponse:
    result = await sweep_once_detailed(
        session_factory=request.app.state.session_factory,
        registry=request.app.state.fleet_registry,
        settings=request.app.state.settings,
        update_health_state=False,
    )
    TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL.inc()
    return SweepResponse(**result)
