"""Tests for MissionPlanner waypoints, ETA rounding, ordering, and determinism."""

import uuid

from app.fleet.registry import BaseInfo
from app.models import DroneReservation
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn


def test_planner_etas_waypoints_ordering_and_determinism():
    planner = MissionPlanner(
        drone_speed_quadcopter_mps=15.0,
        drone_speed_heavy_lift_mps=8.0,
        personnel_speed_mps=12.0,
        equipment_speed_mps=10.0,
    )
    base = BaseInfo(
        id="base-delhi-01",
        name="Delhi",
        latitude=28.6139,
        longitude=77.2090,
        fleet={},
    )
    inc = IncidentIn(
        id=uuid.uuid4(),
        latitude=28.7,
        longitude=77.3,
        incident_type="flood",
        severity="high",
    )
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc.id,
        triage_result_id=uuid.uuid4(),
        nearest_base=base.id,
        distance_km=12.34,
    )
    reservations = [
        DroneReservation(base_id=base.id, unit_type="equipment", unit_subtype="boat", unit_index=1),
        DroneReservation(
            base_id=base.id, unit_type="personnel", unit_subtype="medic", unit_index=1
        ),
        DroneReservation(
            base_id=base.id, unit_type="drone", unit_subtype="quadcopter", unit_index=1
        ),
        DroneReservation(
            base_id=base.id, unit_type="drone", unit_subtype="heavy_lift", unit_index=1
        ),
    ]

    p1 = planner.compute(dispatch, inc, base, reservations)
    p2 = planner.compute(dispatch, inc, base, reservations)
    assert p1 == p2

    # Deployment ordering: drones first, then personnel, then equipment
    assert [a["unit_type"] for a in p1["assignments"]] == [
        "drone",
        "drone",
        "personnel",
        "equipment",
    ]
    etas = {a["unit_subtype"]: a["eta_seconds"] for a in p1["assignments"]}
    assert etas["quadcopter"] == 823  # round(12340 / 15)
    assert etas["heavy_lift"] == 1542  # round(12340 / 8) = round(1542.5) = 1542
    assert p1["estimated_arrival_seconds"] == max(etas.values())
    assert p1["waypoints"][0]["sequence"] == 1 and p1["waypoints"][0]["eta_seconds"] == 0
    assert p1["waypoints"][1]["sequence"] == 2
    assert p1["waypoints"][1]["eta_seconds"] == p1["estimated_arrival_seconds"]
