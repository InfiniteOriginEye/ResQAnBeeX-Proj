"""Read-only REST endpoint returning current full-fleet reservation snapshot for S6 bootstrap."""

import uuid
from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, Request

from app.fleet.state_builder import build_fleet_state_event
from app.schemas import FleetStateListResponse, FleetStateSnapshot

router = APIRouter()

_BOOTSTRAP_PLACEHOLDER_MISSION_ID = uuid.UUID(int=0)


@router.get(
    "/api/v1/fleet-state",
    response_model=FleetStateListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_fleet_state(request: Request) -> FleetStateListResponse:
    """Return reserved counts per subtype for every configured base, sorted by base_id."""
    registry = request.app.state.fleet_registry
    session_factory = request.app.state.session_factory
    bases: list[FleetStateSnapshot] = []

    async with session_factory() as session:
        for base in registry.all_bases():
            evt = await build_fleet_state_event(
                base_id=base.id,
                session=session,
                registry=registry,
                mission_id=_BOOTSTRAP_PLACEHOLDER_MISSION_ID,
                reason="mission_assigned",
            )
            bases.append(
                FleetStateSnapshot(
                    base_id=base.id,
                    reserved_by_subtype=evt["reserved_by_subtype"],
                )
            )

    # Computed after querying DB so snapshot_at reflects the generated state.
    snapshot_at = datetime.now(UTC)
    return FleetStateListResponse(snapshot_at=snapshot_at, bases=bases)
