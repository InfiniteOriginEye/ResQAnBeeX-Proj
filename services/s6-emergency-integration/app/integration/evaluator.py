"""Deterministic dispatch feasibility evaluator for S6 Emergency Data Integration."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import structlog

from app.integration.distance import haversine_km
from app.models import Hazard, Resource
from app.schemas import IncidentIn, TriageIn

logger = structlog.get_logger(__name__)
BLOCKING_SEVERITIES = frozenset({"high", "critical"})


def _effective_available(res: Resource) -> int:
    reserved = int(getattr(res, "reserved_quantity", 0) or 0)
    raw = int(res.quantity) - reserved
    if raw < 0:
        logger.warning(
            "s6.evaluator.negative_effective_availability",
            base_id=res.base_id,
            resource_type=res.resource_type,
            resource_subtype=res.resource_subtype,
            quantity=res.quantity,
            reserved_quantity=reserved,
        )
        return 0
    return raw


def evaluate_dispatch(
    triage: TriageIn,
    incident: IncidentIn,
    resources: list[Resource],
    hazards: list[Hazard],
    *,
    max_base_distance_km: float = 50.0,
    max_hazard_distance_km: float = 10.0,
    decided_at: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate dispatch readiness deterministically from resources and active hazards.

    - Distance ties break alphabetically by base_id.
    - Hazards considered and blocking reasons are ordered alphabetically by hazard id.
    - triage_level comparison is case-insensitive (`triage_level.upper() == "CRITICAL"`).
    """
    timestamp = decided_at or datetime.now(UTC)

    # 1. Identify hazards within radius_km + max_hazard_distance_km
    hazards_in_range: list[Hazard] = []
    for hz in hazards:
        dist = haversine_km(incident.latitude, incident.longitude, hz.latitude, hz.longitude)
        if dist <= hz.radius_km + max_hazard_distance_km:
            hazards_in_range.append(hz)
    hazards_in_range.sort(key=lambda h: h.id)
    hazards_considered = [h.id for h in hazards_in_range]

    blocking_hazards = [
        h for h in hazards_in_range if h.severity.strip().lower() in BLOCKING_SEVERITIES
    ]

    # 2. Group available resources by base_id
    by_base: dict[str, list[Resource]] = defaultdict(list)
    for res in resources:
        if res.availability.strip().lower() == "available" and res.quantity > 0:
            by_base[res.base_id].append(res)

    req = triage.resource_requirements
    required_drones = int(req.drones)
    required_personnel = int(req.personnel)
    required_equipment = [str(eq).strip() for eq in req.equipment if str(eq).strip()]

    # 3. Find candidate bases within max_base_distance_km satisfying ALL requirements
    candidates: list[tuple[float, str, list[Resource]]] = []
    for base_id, base_resources in by_base.items():
        first = base_resources[0]
        dist_km = haversine_km(
            incident.latitude, incident.longitude, first.latitude, first.longitude
        )
        if dist_km > max_base_distance_km:
            continue

        drones_avail = sum(
            _effective_available(r) for r in base_resources if r.resource_type == "drone"
        )
        personnel_avail = sum(
            _effective_available(r) for r in base_resources if r.resource_type == "personnel"
        )
        equip_avail = {
            r.resource_subtype
            for r in base_resources
            if r.resource_type == "equipment" and _effective_available(r) >= 1
        }

        if drones_avail < required_drones:
            continue
        if personnel_avail < required_personnel:
            continue
        if not all(eq in equip_avail for eq in required_equipment):
            continue

        candidates.append((round(dist_km, 2), base_id, base_resources))

    # Stable tie-breaking: smallest rounded distance, then base_id alphabetically
    candidates.sort(key=lambda entry: (entry[0], entry[1]))

    # 4. Compute deterministic decision
    base_result: dict[str, Any] = {
        "id": uuid.uuid4(),
        "incident_id": incident.id,
        "triage_result_id": triage.id,
        "hazards_considered": hazards_considered,
        "decided_at": timestamp,
    }

    if blocking_hazards:
        reasons = [f"hazard_in_area:{h.id}:{h.hazard_type}" for h in blocking_hazards]
        return {
            **base_result,
            "decision": "blocked",
            "reasons": reasons,
            "recommended_assets": {},
            "nearest_base": None,
            "distance_km": None,
        }

    if not candidates:
        is_critical = triage.triage_level.strip().upper() == "CRITICAL"
        reason = (
            "escalate:critical_incident_no_resources"
            if is_critical
            else "insufficient_resources:no_base_satisfies_requirements"
        )
        return {
            **base_result,
            "decision": "blocked",
            "reasons": [reason],
            "recommended_assets": {},
            "nearest_base": None,
            "distance_km": None,
        }

    best_dist, best_base_id, best_resources = candidates[0]
    allocated_ids: list[str] = []
    if required_drones > 0:
        for r in sorted(best_resources, key=lambda x: (x.resource_type, x.resource_subtype)):
            if r.resource_type == "drone" and _effective_available(r) > 0:
                allocated_ids.append(f"{best_base_id}:{r.resource_type}:{r.resource_subtype}")
    if required_personnel > 0:
        for r in sorted(best_resources, key=lambda x: (x.resource_type, x.resource_subtype)):
            if r.resource_type == "personnel" and _effective_available(r) > 0:
                allocated_ids.append(f"{best_base_id}:{r.resource_type}:{r.resource_subtype}")
    for eq in sorted(set(required_equipment)):
        allocated_ids.append(f"{best_base_id}:equipment:{eq}")

    return {
        **base_result,
        "decision": "ready",
        "reasons": [],
        "recommended_assets": {
            "drones": required_drones,
            "personnel": required_personnel,
            "equipment": list(required_equipment),
            "resource_ids": allocated_ids,
        },
        "nearest_base": best_base_id,
        "distance_km": best_dist,
    }
