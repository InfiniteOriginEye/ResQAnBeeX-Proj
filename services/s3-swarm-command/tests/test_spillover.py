"""Unit tests for allocate_with_spillover (chains, exhaustion, concurrency, metrics)."""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app.fleet.registry import BaseInfo, FleetRegistry
from app.fleet.reservation import FleetExhausted, get_reservation_lock
from app.fleet.spillover import allocate_with_spillover
from app.metrics import RESERVATIONS_SPILLOVER_TOTAL
from app.models import DroneReservation


def _make_reg(drone=None, personnel=None, equipment=None) -> FleetRegistry:
    return FleetRegistry(
        {
            "base-delhi-01": BaseInfo(
                id="base-delhi-01",
                name="Delhi Spillover Base",
                latitude=28.6139,
                longitude=77.2090,
                fleet={
                    "drone": drone if drone is not None else {"quadcopter": 4, "heavy_lift": 4},
                    "personnel": (
                        personnel
                        if personnel is not None
                        else {"medic": 5, "rescue_worker": 10, "hazmat": 5}
                    ),
                    "equipment": (
                        equipment
                        if equipment is not None
                        else {"medical_kit": 5, "water_pump": 5, "boat": 5}
                    ),
                },
            )
        }
    )


def _spill(utype: str, primary: str) -> float:
    return RESERVATIONS_SPILLOVER_TOTAL.labels(
        unit_type=utype, primary_subtype=primary
    )._value.get()


async def test_primary_sufficient_no_spillover(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg(drone={"quadcopter": 10, "heavy_lift": 4})
    before = _spill("drone", "quadcopter")
    async with sf() as s:
        rows, summary = await allocate_with_spillover(
            s,
            reg,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            required_count=3,
            chain=["quadcopter", "heavy_lift"],
        )
        await s.commit()
    assert len(rows) == 3
    assert summary == [{"unit_type": "drone", "unit_subtype": "quadcopter", "count": 3}]
    assert _spill("drone", "quadcopter") == before


async def test_spillover_drone_mixed_subtypes(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg(drone={"quadcopter": 4, "heavy_lift": 4})
    before = _spill("drone", "quadcopter")
    async with sf() as s:
        rows, summary = await allocate_with_spillover(
            s,
            reg,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            required_count=6,
            chain=["quadcopter", "heavy_lift"],
        )
        await s.commit()
    assert len(rows) == 6
    assert summary == [
        {"unit_type": "drone", "unit_subtype": "quadcopter", "count": 4},
        {"unit_type": "drone", "unit_subtype": "heavy_lift", "count": 2},
    ]
    assert _spill("drone", "quadcopter") == before + 2


async def test_chain_exhausted_raises_and_rolls_back(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg(drone={"quadcopter": 4, "heavy_lift": 4})
    async with sf() as s:
        with pytest.raises(FleetExhausted, match="quadcopter.*heavy_lift.*8 available"):
            await allocate_with_spillover(
                s,
                reg,
                mission_id=uuid.uuid4(),
                base_id="base-delhi-01",
                unit_type="drone",
                required_count=10,
                chain=["quadcopter", "heavy_lift"],
            )
        await s.rollback()
    async with sf() as chk:
        assert await chk.scalar(select(func.count(DroneReservation.id))) == 0


async def test_primary_zero_capacity_uses_secondary(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg(drone={"heavy_lift": 4})
    before = _spill("drone", "quadcopter")
    async with sf() as s:
        rows, summary = await allocate_with_spillover(
            s,
            reg,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            required_count=3,
            chain=["quadcopter", "heavy_lift"],
        )
        await s.commit()
    assert len(rows) == 3
    assert summary == [{"unit_type": "drone", "unit_subtype": "heavy_lift", "count": 3}]
    assert _spill("drone", "quadcopter") == before + 3


async def test_personnel_three_tier_chain_stops_when_met(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg()
    before = _spill("personnel", "medic")
    async with sf() as s:
        rows, summary = await allocate_with_spillover(
            s,
            reg,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="personnel",
            required_count=8,
            chain=["medic", "rescue_worker", "hazmat"],
        )
        await s.commit()
    assert len(rows) == 8
    assert summary == [
        {"unit_type": "personnel", "unit_subtype": "medic", "count": 5},
        {"unit_type": "personnel", "unit_subtype": "rescue_worker", "count": 3},
    ]
    assert _spill("personnel", "medic") == before + 3


async def test_equipment_length_one_no_spillover_and_edge_cases(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg(equipment={"medical_kit": 5})
    async with sf() as s:
        r0, s0 = await allocate_with_spillover(
            s,
            reg,
            mission_id=uuid.uuid4(),
            base_id="base-delhi-01",
            unit_type="drone",
            required_count=0,
            chain=["quadcopter"],
        )
        assert r0 == [] and s0 == []

        with pytest.raises(FleetExhausted, match="empty chain"):
            await allocate_with_spillover(
                s,
                reg,
                mission_id=uuid.uuid4(),
                base_id="base-delhi-01",
                unit_type="drone",
                required_count=3,
                chain=[],
            )

        with pytest.raises(FleetExhausted, match="missing equipment subtype boat"):
            await allocate_with_spillover(
                s,
                reg,
                mission_id=uuid.uuid4(),
                base_id="base-delhi-01",
                unit_type="equipment",
                required_count=1,
                chain=["boat"],
            )


async def test_concurrent_spillover_no_overlap(db_session_factory):
    _, sf = db_session_factory
    reg = _make_reg(drone={"quadcopter": 4, "heavy_lift": 4})

    async def _run():
        async with sf() as s:
            async with get_reservation_lock("base-delhi-01", "drone", "heavy_lift"):
                async with get_reservation_lock("base-delhi-01", "drone", "quadcopter"):
                    rows, _ = await allocate_with_spillover(
                        s,
                        reg,
                        mission_id=uuid.uuid4(),
                        base_id="base-delhi-01",
                        unit_type="drone",
                        required_count=4,
                        chain=["quadcopter", "heavy_lift"],
                    )
                    await s.commit()
                    return {(r.unit_subtype, r.unit_index) for r in rows}

    a, b = await asyncio.gather(_run(), _run())
    assert len(a) == 4 and len(b) == 4
    assert a.isdisjoint(b)
