"""Deterministic mission planner computing base -> incident waypoints and per-unit ETAs."""

from typing import Any

from app.fleet.registry import BaseInfo
from app.fleet.unit_ids import synthesize_unit_id
from app.models import DroneReservation
from app.schemas import DispatchReadyIn, IncidentIn

TYPE_PRIORITY = {"drone": 0, "personnel": 1, "equipment": 2}


class MissionPlanner:
    def __init__(
        self,
        *,
        drone_speed_quadcopter_mps: float = 15.0,
        drone_speed_heavy_lift_mps: float = 8.0,
        personnel_speed_mps: float = 12.0,
        equipment_speed_mps: float = 10.0,
        default_speed_mps: float = 10.0,
    ) -> None:
        self.drone_speed_quadcopter_mps = drone_speed_quadcopter_mps
        self.drone_speed_heavy_lift_mps = drone_speed_heavy_lift_mps
        self.personnel_speed_mps = personnel_speed_mps
        self.equipment_speed_mps = equipment_speed_mps
        self.default_speed_mps = default_speed_mps

    def speed_for(self, unit_type: str, unit_subtype: str) -> float:
        ut = unit_type.strip().lower()
        us = unit_subtype.strip().lower()
        if ut == "drone":
            if us == "quadcopter":
                return self.drone_speed_quadcopter_mps
            if us == "heavy_lift":
                return self.drone_speed_heavy_lift_mps
        if ut == "personnel":
            return self.personnel_speed_mps
        if ut == "equipment":
            return self.equipment_speed_mps
        return self.default_speed_mps

    def compute(
        self,
        dispatch: DispatchReadyIn,
        incident: IncidentIn,
        base: BaseInfo,
        reservations: list[DroneReservation],
    ) -> dict[str, Any]:
        distance_m = dispatch.distance_km * 1000.0

        ordered = sorted(
            reservations,
            key=lambda r: (TYPE_PRIORITY.get(r.unit_type, 9), r.unit_subtype, r.unit_index),
        )

        assignments: list[dict[str, Any]] = []
        max_eta = 0
        for res in ordered:
            speed = max(0.1, self.speed_for(res.unit_type, res.unit_subtype))
            eta_seconds = int(round(distance_m / speed))
            max_eta = max(max_eta, eta_seconds)
            assignments.append(
                {
                    "unit_id": synthesize_unit_id(
                        res.base_id, res.unit_type, res.unit_subtype, res.unit_index
                    ),
                    "unit_type": res.unit_type,
                    "unit_subtype": res.unit_subtype,
                    "unit_index": res.unit_index,
                    "eta_seconds": eta_seconds,
                }
            )

        waypoints = [
            {
                "sequence": 1,
                "latitude": base.latitude,
                "longitude": base.longitude,
                "label": "base",
                "eta_seconds": 0,
            },
            {
                "sequence": 2,
                "latitude": incident.latitude,
                "longitude": incident.longitude,
                "label": "incident",
                "eta_seconds": max_eta,
            },
        ]

        return {
            "waypoints": waypoints,
            "assignments": assignments,
            "estimated_arrival_seconds": max_eta,
        }
