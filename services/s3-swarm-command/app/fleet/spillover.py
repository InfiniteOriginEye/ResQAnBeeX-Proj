"""Configurable subtype spillover allocation for S3 fleet reservations (Phase 18)."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fleet.registry import FleetRegistry
from app.fleet.reservation import FleetExhausted, reserve_partial
from app.metrics import RESERVATIONS_SPILLOVER_TOTAL
from app.models import DroneReservation


async def allocate_with_spillover(
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    mission_id: uuid.UUID,
    base_id: str,
    unit_type: str,
    required_count: int,
    chain: list[str] | tuple[str, ...],
    max_unit_index: int = 1000,
    record_metrics: bool = True,
) -> tuple[list[DroneReservation], list[dict[str, Any]]]:
    """Allocate `required_count` units trying subtypes in `chain` order (FIFO).

    Raises FleetExhausted if the entire chain cannot meet `required_count`.
    Caller is responsible for rolling back `session` on FleetExhausted.
    """
    if required_count <= 0:
        return [], []
    chain_list = [str(s).strip() for s in chain if str(s).strip()]
    if not chain_list:
        raise FleetExhausted("empty chain")

    primary_subtype = chain_list[0]
    remaining = required_count
    reservations: list[DroneReservation] = []
    summary: list[dict[str, Any]] = []

    for subtype in chain_list:
        rows, allocated = await reserve_partial(
            session=session,
            registry=registry,
            mission_id=mission_id,
            base_id=base_id,
            unit_type=unit_type,
            unit_subtype=subtype,
            count=remaining,
            max_unit_index=max_unit_index,
        )
        if allocated > 0:
            reservations.extend(rows)
            summary.append(
                {
                    "unit_type": unit_type,
                    "unit_subtype": subtype,
                    "count": allocated,
                }
            )
            remaining -= allocated
        if remaining == 0:
            break

    if remaining > 0:
        provided = required_count - remaining
        if len(chain_list) == 1 and unit_type == "equipment":
            if not registry.has_subtype(base_id, unit_type, primary_subtype):
                raise FleetExhausted(f"missing equipment subtype {primary_subtype}")
        raise FleetExhausted(
            f"chain_exhausted: needed {required_count} {unit_type} from {base_id}, "
            f"chain {chain_list} provided {provided} available"
        )

    # Record spillover units (allocated from any subtype after chain[0])
    if record_metrics:
        spillover_units = sum(
            item["count"] for item in summary if item["unit_subtype"] != primary_subtype
        )
        if spillover_units > 0:
            RESERVATIONS_SPILLOVER_TOTAL.labels(
                unit_type=unit_type,
                primary_subtype=primary_subtype,
            ).inc(spillover_units)

    return reservations, summary
