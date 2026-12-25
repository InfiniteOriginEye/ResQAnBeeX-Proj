"""End-to-end service-layer tests for S3 spillover policy, rollback, and fleet.state."""

import uuid

from sqlalchemy import func, select

from app.fleet.registry import BaseInfo, FleetRegistry
from app.metrics import MISSIONS_WITH_SPILLOVER_TOTAL, RESERVATIONS_SPILLOVER_TOTAL
from app.models import DroneReservation, SwarmOutbox
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeS1Client


def _base_reg(drone=None, equipment=None) -> FleetRegistry:
    return FleetRegistry(
        {
            "base-delhi-01": BaseInfo(
                id="base-delhi-01",
                name="Delhi Test",
                latitude=28.6139,
                longitude=77.2090,
                fleet={
                    "drone": drone if drone is not None else {"quadcopter": 4, "heavy_lift": 4},
                    "personnel": {"medic": 10, "rescue_worker": 5, "hazmat": 2},
                    "equipment": (
                        equipment
                        if equipment is not None
                        else {"medical_kit": 5, "water_pump": 5, "boat": 5}
                    ),
                },
            )
        }
    )


def _dispatch_and_s1(drones: int, personnel: int = 2, equipment=None):
    inc_id = uuid.uuid4()
    dispatch = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=4.0,
        recommended_assets=RecommendedAssetsIn(
            drones=drones,
            personnel=personnel,
            equipment=equipment or [],
        ),
    )
    s1 = FakeS1Client(
        {
            str(inc_id): IncidentIn(
                id=inc_id,
                latitude=28.62,
                longitude=77.21,
                incident_type="flood",
                severity="high",
            )
        }
    )
    return dispatch, s1


async def test_service_spillover_assigns_mixed_and_updates_fleet_state(db_session_factory):
    _, sf = db_session_factory
    reg = _base_reg()
    dispatch, s1 = _dispatch_and_s1(drones=6)
    before_units = RESERVATIONS_SPILLOVER_TOTAL.labels(
        unit_type="drone", primary_subtype="quadcopter"
    )._value.get()
    before_m = MISSIONS_WITH_SPILLOVER_TOTAL._value.get()

    async with sf() as s:
        m = await process_dispatch_ready(
            dispatch,
            s,
            s1_client=s1,
            registry=reg,
            planner=MissionPlanner(),
            spillover_enabled=True,
            spillover_chains={
                "drone": ["quadcopter", "heavy_lift"],
                "personnel": ["medic", "rescue_worker", "hazmat"],
            },
        )
    assert m is not None and m.status == "assigned"
    drone_subtypes = [a["unit_subtype"] for a in m.assignments if a["unit_type"] == "drone"]
    assert sorted(drone_subtypes) == [
        "heavy_lift",
        "heavy_lift",
        "quadcopter",
        "quadcopter",
        "quadcopter",
        "quadcopter",
    ]
    # Verify per-subtype speeds applied in planner (heavy_lift slower than quadcopter)
    etas = {a["unit_subtype"]: a["eta_seconds"] for a in m.assignments if a["unit_type"] == "drone"}
    assert etas["heavy_lift"] > etas["quadcopter"]

    assert (
        RESERVATIONS_SPILLOVER_TOTAL.labels(
            unit_type="drone", primary_subtype="quadcopter"
        )._value.get()
        == before_units + 2
    )
    assert MISSIONS_WITH_SPILLOVER_TOTAL._value.get() == before_m + 1

    async with sf() as s:
        fleet_out = await s.scalar(
            select(SwarmOutbox).where(
                SwarmOutbox.mission_id == m.id, SwarmOutbox.topic == "fleet.state"
            )
        )
    assert fleet_out.payload["reserved_by_subtype"]["drone:quadcopter"] == 4
    assert fleet_out.payload["reserved_by_subtype"]["drone:heavy_lift"] == 2


async def test_service_exact_total_and_exhausted_rollback(db_session_factory):
    _, sf = db_session_factory
    reg = _base_reg()
    d_ok, s1_ok = _dispatch_and_s1(drones=8)
    async with sf() as s:
        m_ok = await process_dispatch_ready(
            d_ok,
            s,
            s1_client=s1_ok,
            registry=reg,
            planner=MissionPlanner(),
            spillover_enabled=True,
            spillover_chains={"drone": ["quadcopter", "heavy_lift"], "personnel": ["medic"]},
        )
    assert m_ok is not None and m_ok.status == "assigned"

    # Separate DB capacity check: need 9 with 8 max -> rejected, zero rows for that mission
    d_fail, s1_fail = _dispatch_and_s1(drones=9)
    async with sf() as s:
        m_fail = await process_dispatch_ready(
            d_fail,
            s,
            s1_client=s1_fail,
            registry=reg,
            planner=MissionPlanner(),
            spillover_enabled=True,
            spillover_chains={"drone": ["quadcopter", "heavy_lift"], "personnel": ["medic"]},
        )
    assert m_fail is not None and m_fail.status == "rejected"
    assert m_fail.outcome_reason == "insufficient_fleet_capacity"
    async with sf() as s:
        cnt = await s.scalar(
            select(func.count(DroneReservation.id)).where(DroneReservation.mission_id == m_fail.id)
        )
    assert cnt == 0


async def test_service_spillover_disabled_rejects(db_session_factory):
    _, sf = db_session_factory
    reg = _base_reg()
    dispatch, s1 = _dispatch_and_s1(drones=6)
    async with sf() as s:
        m = await process_dispatch_ready(
            dispatch,
            s,
            s1_client=s1,
            registry=reg,
            planner=MissionPlanner(),
            spillover_enabled=False,
            spillover_chains={"drone": ["quadcopter", "heavy_lift"], "personnel": ["medic"]},
        )
    assert m is not None and m.status == "rejected"


async def test_service_equipment_opt_in_spillover(db_session_factory):
    _, sf = db_session_factory
    reg = _base_reg(equipment={"first_aid_kit": 5})
    dispatch, s1 = _dispatch_and_s1(drones=2, equipment=["medical_kit"])
    async with sf() as s:
        m = await process_dispatch_ready(
            dispatch,
            s,
            s1_client=s1,
            registry=reg,
            planner=MissionPlanner(),
            spillover_enabled=True,
            spillover_chains={
                "drone": ["quadcopter", "heavy_lift"],
                "personnel": ["medic"],
                "equipment": ["medical_kit", "first_aid_kit"],
            },
        )
    assert m is not None and m.status == "assigned"
    eq = [a["unit_subtype"] for a in m.assignments if a["unit_type"] == "equipment"]
    assert eq == ["first_aid_kit"]
