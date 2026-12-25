"""Fleet registry, unit ID synthesis, and concurrency-safe reservation package."""

from app.fleet.registry import BaseInfo, FleetRegistry, load_bases_registry, warn_on_s6_mismatch
from app.fleet.reservation import FleetExhausted, parse_allocations, reserve_units
from app.fleet.unit_ids import parse_unit_id, synthesize_unit_id

__all__ = [
    "BaseInfo",
    "FleetExhausted",
    "FleetRegistry",
    "load_bases_registry",
    "parse_allocations",
    "parse_unit_id",
    "reserve_units",
    "synthesize_unit_id",
    "warn_on_s6_mismatch",
]
