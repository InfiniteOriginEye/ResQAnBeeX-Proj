"""Read-only REST endpoints exposing S6 bases (with capacity) and hazards."""

from datetime import UTC, datetime

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select

from app.models import Hazard, Resource
from app.schemas import BaseListResponse, BaseOut, BaseResourceCounts, HazardListResponse, HazardOut

router = APIRouter()


@router.get(
    "/api/v1/bases",
    response_model=BaseListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_bases(request: Request) -> BaseListResponse:
    """List emergency bases grouped from resource_inventory with quantity and reserved counts."""
    stmt = (
        select(
            Resource.base_id,
            Resource.base_name,
            Resource.latitude,
            Resource.longitude,
            Resource.resource_type,
            Resource.resource_subtype,
            func.sum(Resource.quantity).label("quantity"),
            func.sum(Resource.reserved_quantity).label("reserved_quantity"),
        )
        .group_by(
            Resource.base_id,
            Resource.base_name,
            Resource.latitude,
            Resource.longitude,
            Resource.resource_type,
            Resource.resource_subtype,
        )
        .order_by(
            Resource.base_id.asc(),
            Resource.resource_type.asc(),
            Resource.resource_subtype.asc(),
        )
    )

    async with request.app.state.session_factory() as session:
        result = await session.execute(stmt)
        rows = result.all()

    bases: dict[str, BaseOut] = {}
    for row in rows:
        base = bases.get(row.base_id)
        if base is None:
            base = BaseOut(
                id=row.base_id,
                name=row.base_name,
                latitude=row.latitude,
                longitude=row.longitude,
                resources={},
                total_units=0,
                total_reserved=0,
            )
            bases[row.base_id] = base
        qty = int(row.quantity or 0)
        reserved = int(row.reserved_quantity or 0)
        type_bucket = base.resources.setdefault(row.resource_type, {})
        type_bucket[row.resource_subtype] = BaseResourceCounts(
            quantity=qty,
            reserved_quantity=reserved,
        )
        base.total_units += qty
        base.total_reserved += reserved

    items = [bases[base_id] for base_id in sorted(bases.keys())]
    return BaseListResponse(items=items, total=len(items))


@router.get(
    "/api/v1/hazards",
    response_model=HazardListResponse,
    dependencies=[Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ))],
)
async def get_hazards(
    request: Request,
    active_only: bool = Query(default=True),
    severity: str | None = Query(default=None),
) -> HazardListResponse:
    """List hazards sorted by id ascending, optionally filtered by active window and severity."""
    stmt = select(Hazard)
    if active_only:
        now = datetime.now(UTC)
        stmt = stmt.where(or_(Hazard.expected_end_at.is_(None), Hazard.expected_end_at > now))
    if severity is not None and severity.strip():
        normalized = severity.strip().lower()
        stmt = stmt.where(func.lower(Hazard.severity) == normalized)
    stmt = stmt.order_by(Hazard.id.asc())

    async with request.app.state.session_factory() as session:
        rows = list((await session.scalars(stmt)).all())

    items = [
        HazardOut(
            id=row.id,
            type=row.hazard_type,
            latitude=row.latitude,
            longitude=row.longitude,
            radius_km=row.radius_km,
            severity=row.severity,
            started_at=row.started_at,
            expected_end_at=row.expected_end_at,
            description=row.description,
        )
        for row in rows
    ]
    return HazardListResponse(items=items, total=len(items))
