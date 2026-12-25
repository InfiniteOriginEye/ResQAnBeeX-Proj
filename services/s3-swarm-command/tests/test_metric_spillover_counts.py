"""Tests verifying spillover metric counts including rollback safety."""

import uuid

from app.fleet.registry import BaseInfo, FleetRegistry
from app.metrics import MISSIONS_WITH_SPILLOVER_TOTAL, RESERVATIONS_SPILLOVER_TOTAL
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from tests.conftest import FakeS1Client


async def test_multi_type_spillover_counts_one_mission_and_rollback_counts_zero(db_session_factory):
    _, sf = db_session_factory
    reg = FleetRegistry(
        {
            "base-delhi-01": BaseInfo(
                id="base-delhi-01",
                name="Delhi",
                latitude=28.6,
                longitude=77.2,
                fleet={
                    "drone": {"quadcopter": 4, "heavy_lift": 4},
                    "personnel": {"medic": 2, "rescue_worker": 5},
                    "equipment": {"medical_kit": 2},
                },
            )
        }
    )
    inc_id = uuid.uuid4()
    s1 = FakeS1Client(
        {
            str(inc_id): IncidentIn(
                id=inc_id, latitude=28.6, longitude=77.2, incident_type="flood", severity="high"
            )
        }
    )
    chains = {"drone": ["quadcopter", "heavy_lift"], "personnel": ["medic", "rescue_worker"]}

    before_d = RESERVATIONS_SPILLOVER_TOTAL.labels(
        unit_type="drone", primary_subtype="quadcopter"
    )._value.get()
    before_p = RESERVATIONS_SPILLOVER_TOTAL.labels(
        unit_type="personnel", primary_subtype="medic"
    )._value.get()
    before_m = MISSIONS_WITH_SPILLOVER_TOTAL._value.get()

    # Equipment 'boat' missing -> whole mission rolls back -> ZERO spillover metric increment
    d_fail = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=2.0,
        recommended_assets=RecommendedAssetsIn(drones=6, personnel=4, equipment=["boat"]),
    )
    async with sf() as s:
        m_fail = await process_dispatch_ready(
            d_fail, s, s1_client=s1, registry=reg, planner=MissionPlanner(), spillover_chains=chains
        )
    assert m_fail.status == "rejected"
    assert (
        RESERVATIONS_SPILLOVER_TOTAL.labels(
            unit_type="drone", primary_subtype="quadcopter"
        )._value.get()
        == before_d
    )
    assert MISSIONS_WITH_SPILLOVER_TOTAL._value.get() == before_m

    # Now succeed with BOTH drone and personnel spillover -> mission counter += 1
    d_ok = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_id,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=2.0,
        recommended_assets=RecommendedAssetsIn(drones=6, personnel=5, equipment=["medical_kit"]),
    )
    async with sf() as s:
        m_ok = await process_dispatch_ready(
            d_ok, s, s1_client=s1, registry=reg, planner=MissionPlanner(), spillover_chains=chains
        )
    assert m_ok.status == "assigned"
    assert (
        RESERVATIONS_SPILLOVER_TOTAL.labels(
            unit_type="drone", primary_subtype="quadcopter"
        )._value.get()
        == before_d + 2
    )
    assert (
        RESERVATIONS_SPILLOVER_TOTAL.labels(
            unit_type="personnel", primary_subtype="medic"
        )._value.get()
        == before_p + 3
    )
    assert MISSIONS_WITH_SPILLOVER_TOTAL._value.get() == before_m + 1
