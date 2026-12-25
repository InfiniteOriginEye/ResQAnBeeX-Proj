"""Tests for deterministic dispatch evaluator (ready, hazard block, resources, ties)."""

import uuid
from datetime import UTC, datetime

from app.integration.evaluator import evaluate_dispatch
from app.schemas import IncidentIn, ResourceRequirementsIn, TriageIn
from tests.conftest import make_hazard, make_resource


def _delhi_incident() -> IncidentIn:
    return IncidentIn(
        id=uuid.uuid4(),
        incident_type="flood",
        severity="high",
        latitude=28.6139,
        longitude=77.2090,
    )


def _triage(
    inc_id: uuid.UUID,
    drones: int = 4,
    personnel: int = 5,
    equipment: list[str] | None = None,
    triage_level: str = "HIGH",
) -> TriageIn:
    return TriageIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_level=triage_level,
        resource_requirements=ResourceRequirementsIn(
            drones=drones,
            personnel=personnel,
            equipment=equipment if equipment is not None else ["medical_kit"],
        ),
    )


def test_delhi_ready_with_low_severity_weather_hazard():
    inc = _delhi_incident()
    tri = _triage(inc.id, drones=4, personnel=5, equipment=["medical_kit"])
    resources = [
        make_resource("base-delhi-01", 28.6139, 77.2090, "drone", "quadcopter", 8),
        make_resource("base-delhi-01", 28.6139, 77.2090, "drone", "heavy_lift", 2),
        make_resource("base-delhi-01", 28.6139, 77.2090, "personnel", "medic", 15),
        make_resource("base-delhi-01", 28.6139, 77.2090, "equipment", "medical_kit", 20),
    ]
    hazards = [make_hazard("hz-weather-delhi-01", "weather", 28.6139, 77.2090, 20.0, "low")]

    res = evaluate_dispatch(tri, inc, resources, hazards)
    assert res["decision"] == "ready"
    assert res["nearest_base"] == "base-delhi-01"
    assert res["distance_km"] < 1.0
    assert res["hazards_considered"] == ["hz-weather-delhi-01"]
    assert res["recommended_assets"]["resource_ids"]


def test_drone_exact_boundary_ready_vs_short_blocked():
    inc = _delhi_incident()
    resources = [
        make_resource("base-delhi-01", 28.6139, 77.2090, "drone", "quadcopter", 8),
        make_resource("base-delhi-01", 28.6139, 77.2090, "drone", "heavy_lift", 2),
        make_resource("base-delhi-01", 28.6139, 77.2090, "personnel", "medic", 15),
        make_resource("base-mumbai-01", 19.0760, 72.8777, "drone", "quadcopter", 6),
    ]

    ok = evaluate_dispatch(
        _triage(inc.id, drones=10, personnel=5, equipment=[]), inc, resources, []
    )
    assert ok["decision"] == "ready"

    short = evaluate_dispatch(
        _triage(inc.id, drones=11, personnel=5, equipment=[]), inc, resources, []
    )
    assert short["decision"] == "blocked"
    assert short["reasons"] == ["insufficient_resources:no_base_satisfies_requirements"]


def test_required_equipment_missing_blocks_dispatch():
    inc = _delhi_incident()
    tri = _triage(inc.id, drones=2, personnel=2, equipment=["water_pump"])
    resources = [
        make_resource("base-delhi-01", 28.6139, 77.2090, "drone", "quadcopter", 8),
        make_resource("base-delhi-01", 28.6139, 77.2090, "personnel", "medic", 15),
    ]
    res = evaluate_dispatch(tri, inc, resources, [])
    assert res["decision"] == "blocked"
    assert res["reasons"] == ["insufficient_resources:no_base_satisfies_requirements"]


def test_high_severity_hazard_blocks_mumbai():
    inc = IncidentIn(
        id=uuid.uuid4(),
        incident_type="fire",
        severity="medium",
        latitude=19.0760,
        longitude=72.8777,
    )
    tri = _triage(inc.id, drones=2, personnel=4, equipment=["fire_tender"])
    resources = [
        make_resource("base-mumbai-01", 19.0760, 72.8777, "drone", "quadcopter", 10),
        make_resource("base-mumbai-01", 19.0760, 72.8777, "personnel", "medic", 20),
        make_resource("base-mumbai-01", 19.0760, 72.8777, "equipment", "fire_tender", 8),
    ]
    hazards = [make_hazard("hz-fire-mumbai-01", "fire", 19.0760, 72.8777, 5.0, "high")]

    res = evaluate_dispatch(tri, inc, resources, hazards)
    assert res["decision"] == "blocked"
    assert res["reasons"] == ["hazard_in_area:hz-fire-mumbai-01:fire"]


def test_no_base_within_50km_and_critical_escalation():
    inc = _delhi_incident()
    far_resources = [
        make_resource("base-mumbai-01", 19.0760, 72.8777, "drone", "quadcopter", 10),
        make_resource("base-mumbai-01", 19.0760, 72.8777, "personnel", "medic", 20),
    ]
    normal = evaluate_dispatch(
        _triage(inc.id, drones=2, personnel=2, equipment=[], triage_level="HIGH"),
        inc,
        far_resources,
        [],
    )
    assert normal["decision"] == "blocked"
    assert normal["reasons"] == ["insufficient_resources:no_base_satisfies_requirements"]

    crit = evaluate_dispatch(
        _triage(inc.id, drones=2, personnel=2, equipment=[], triage_level="critical"),
        inc,
        far_resources,
        [],
    )
    assert crit["decision"] == "blocked"
    assert crit["reasons"] == ["escalate:critical_incident_no_resources"]


def test_distance_tie_breaks_alphabetically_and_is_deterministic():
    inc = _delhi_incident()
    tri = _triage(inc.id, drones=2, personnel=2, equipment=[])
    resources = [
        make_resource("base-zeta", 28.6139, 77.2090, "drone", "quadcopter", 5),
        make_resource("base-zeta", 28.6139, 77.2090, "personnel", "medic", 5),
        make_resource("base-alpha", 28.6139, 77.2090, "drone", "quadcopter", 5),
        make_resource("base-alpha", 28.6139, 77.2090, "personnel", "medic", 5),
    ]
    fixed_ts = datetime.now(UTC)
    r1 = evaluate_dispatch(tri, inc, resources, [], decided_at=fixed_ts)
    r2 = evaluate_dispatch(tri, inc, resources, [], decided_at=fixed_ts)
    assert r1["nearest_base"] == "base-alpha"
    assert r1["recommended_assets"] == r2["recommended_assets"]
    assert r1["distance_km"] == r2["distance_km"]


def test_effective_availability_with_reserved_quantity():
    inc = _delhi_incident()
    resources = [
        make_resource(
            "base-delhi-01", 28.6139, 77.2090, "drone", "quadcopter", 10, reserved_quantity=3
        ),
        make_resource(
            "base-delhi-01", 28.6139, 77.2090, "drone", "heavy_lift", 2, reserved_quantity=2
        ),
        make_resource("base-delhi-01", 28.6139, 77.2090, "personnel", "medic", 10),
    ]
    # effective drones = 7 + 0 = 7; requirement 8 -> blocked
    blocked = evaluate_dispatch(
        _triage(inc.id, drones=8, personnel=2, equipment=[]), inc, resources, []
    )
    assert blocked["decision"] == "blocked"

    # reserved=7 -> effective=3; requirement 3 -> ready; exhausted heavy_lift excluded
    resources_edge = [
        make_resource(
            "base-delhi-01", 28.6139, 77.2090, "drone", "quadcopter", 10, reserved_quantity=7
        ),
        make_resource(
            "base-delhi-01", 28.6139, 77.2090, "drone", "heavy_lift", 2, reserved_quantity=2
        ),
        make_resource("base-delhi-01", 28.6139, 77.2090, "personnel", "medic", 10),
    ]
    ready = evaluate_dispatch(
        _triage(inc.id, drones=3, personnel=2, equipment=[]), inc, resources_edge, []
    )
    assert ready["decision"] == "ready"
    assert "base-delhi-01:drone:quadcopter" in ready["recommended_assets"]["resource_ids"]
    assert "base-delhi-01:drone:heavy_lift" not in ready["recommended_assets"]["resource_ids"]

    # reserved=10 -> effective=0; requirement 1 -> blocked
    resources_zero = [
        make_resource(
            "base-delhi-01", 28.6139, 77.2090, "drone", "quadcopter", 10, reserved_quantity=10
        ),
        make_resource("base-delhi-01", 28.6139, 77.2090, "personnel", "medic", 10),
    ]
    zero = evaluate_dispatch(
        _triage(inc.id, drones=1, personnel=2, equipment=[]), inc, resources_zero, []
    )
    assert zero["decision"] == "blocked"
