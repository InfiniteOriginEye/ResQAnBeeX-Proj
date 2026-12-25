"""Tests for YAML seeding, memory adapter filtering, and HTTP stub adapters."""

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import Hazard, Resource
from app.sources.http import HTTPHazardSource, HTTPResourceSource
from app.sources.memory import MemoryResourceSource
from app.sources.seed import seed_from_yaml
from tests.conftest import make_resource


async def test_yaml_seed_loads_seven_bases_and_hazards_idempotently(
    db_session_factory, resources_yaml: Path, hazards_yaml: Path
):
    _, factory = db_session_factory
    async with factory() as session:
        res_c1, hz_c1 = await seed_from_yaml(session, resources_yaml, hazards_yaml)
        res_c2, hz_c2 = await seed_from_yaml(session, resources_yaml, hazards_yaml)
        total_res = await session.scalar(select(func.count(Resource.id)))
        total_hz = await session.scalar(select(func.count(Hazard.id)))

    assert hz_c1 == 8 and hz_c2 == 8
    assert res_c1 == res_c2 == 175  # 7 bases * (2 drone + 3 personnel + 20 equipment)
    assert total_res == 175
    assert total_hz == 8


async def test_malformed_yaml_fails_fast(db_session_factory, tmp_path: Path, hazards_yaml: Path):
    _, factory = db_session_factory
    bad = tmp_path / "bad_resources.yaml"
    bad.write_text("bases: [broken", encoding="utf-8")
    async with factory() as session:
        with pytest.raises(ValueError):
            await seed_from_yaml(session, bad, hazards_yaml)


async def test_memory_resource_source_filters_to_available(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        session.add_all(
            [
                make_resource("b1", 28.6, 77.2, "drone", "quadcopter", 4, "available"),
                make_resource("b1", 28.6, 77.2, "drone", "heavy_lift", 2, "maintenance"),
            ]
        )
        await session.commit()
        rows = await MemoryResourceSource().list_available_resources(session)

    assert len(rows) == 1
    assert rows[0].resource_subtype == "quadcopter"


async def test_http_stub_sources_raise_not_implemented(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        with pytest.raises(NotImplementedError, match="Phase 6"):
            await HTTPResourceSource().list_available_resources(session)
        with pytest.raises(NotImplementedError, match="Phase 6"):
            await HTTPHazardSource().list_active_hazards(session)


async def test_s3_bases_and_s6_resources_match_all_seven_cities_zero_drift(
    resources_yaml: Path,
):
    import yaml

    s3_path = resources_yaml.parents[2] / "s3-swarm-command" / "config" / "bases.yaml"
    s3_bases = yaml.safe_load(s3_path.read_text(encoding="utf-8"))["bases"]
    s6_bases = yaml.safe_load(resources_yaml.read_text(encoding="utf-8"))["bases"]
    assert len(s3_bases) == len(s6_bases) == 7

    s3_by_id = {b["id"]: b for b in s3_bases}
    s6_by_id = {b["id"]: b for b in s6_bases}
    assert set(s3_by_id.keys()) == set(s6_by_id.keys())

    for base_id, s3_b in s3_by_id.items():
        s6_b = s6_by_id[base_id]
        assert s3_b["latitude"] == s6_b["latitude"]
        assert s3_b["longitude"] == s6_b["longitude"]
        s6_fleet: dict[str, dict[str, int]] = {}
        for item in s6_b["resources"]:
            s6_fleet.setdefault(item["type"], {})[item["subtype"]] = int(item["quantity"])
        assert s3_b["fleet"] == s6_fleet
