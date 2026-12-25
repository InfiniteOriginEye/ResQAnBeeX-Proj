"""Tests for S3 full-snapshot fleet.state event builder."""

import uuid

from app.fleet.reservation import reserve_units
from app.fleet.state_builder import build_fleet_state_event


async def test_state_builder_empty_snapshot_has_all_subtypes_zero(
    db_session_factory, full_registry
):
    _, factory = db_session_factory
    async with factory() as session:
        event = await build_fleet_state_event(
            "base-delhi-01", session, full_registry, mission_id=uuid.uuid4()
        )
    assert event["base_id"] == "base-delhi-01"
    assert event["reason"] == "mission_assigned"
    assert event["assigned_at"].endswith("+00:00") or event["assigned_at"].endswith("Z")
    # 2 drone + 3 personnel + 20 equipment = 25 subtypes
    assert len(event["reserved_by_subtype"]) == 25
    assert all(val == 0 for val in event["reserved_by_subtype"].values())


async def test_state_builder_counts_reserved_units_and_determinism(
    db_session_factory, full_registry
):
    _, factory = db_session_factory
    async with factory() as session:
        await reserve_units(
            session,
            full_registry,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            unit_subtype="quadcopter",
            count=3,
        )
        e1 = await build_fleet_state_event(
            "base-delhi-01", session, full_registry, mission_id=uuid.uuid4()
        )
        e2 = await build_fleet_state_event(
            "base-delhi-01", session, full_registry, mission_id=uuid.uuid4()
        )
    assert e1["reserved_by_subtype"]["drone:quadcopter"] == 3
    assert e1["reserved_by_subtype"]["drone:heavy_lift"] == 0
    assert e1["reserved_by_subtype"] == e2["reserved_by_subtype"]
