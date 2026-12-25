"""Tests for bases.yaml loading, capacity lookup, primary validation, and S6 mismatch warning."""

from pathlib import Path

import pytest

from app.fleet.registry import load_bases_registry, warn_on_s6_mismatch


def test_bases_yaml_loads_seven_bases_matching_s6_totals(bases_yaml: Path):
    reg = load_bases_registry(bases_yaml)
    assert reg.base_count == 7
    assert reg.capacity("base-delhi-01", "drone", "quadcopter") == 10
    assert reg.capacity("base-delhi-01", "drone", "heavy_lift") == 4
    assert reg.capacity("base-delhi-01", "personnel", "medic") == 20
    assert reg.capacity("base-delhi-01", "equipment", "water_pump") == 8
    assert reg.capacity("base-mumbai-01", "equipment", "medical_kit") == 20
    assert reg.capacity("base-chennai-01", "drone", "quadcopter") == 8
    assert reg.capacity("base-pune-01", "drone", "quadcopter") == 6
    assert reg.capacity("base-bengaluru-01", "drone", "quadcopter") == 10
    assert reg.capacity("unknown-base", "drone", "quadcopter") == 0
    assert reg.total_units() == 1300


def test_multi_region_unique_ids_coords_and_nonzero_types(bases_yaml: Path):
    reg = load_bases_registry(bases_yaml)
    bases = reg.all_bases()
    assert len(bases) == 7
    assert len({b.id for b in bases}) == 7
    assert len({(b.latitude, b.longitude) for b in bases}) == 7
    for base in bases:
        assert sum(base.fleet.get("drone", {}).values()) >= 1
        assert sum(base.fleet.get("personnel", {}).values()) >= 1
        assert sum(base.fleet.get("equipment", {}).values()) >= 1


def test_malformed_bases_yaml_fails_fast(tmp_path: Path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("bases: [broken", encoding="utf-8")
    with pytest.raises(ValueError):
        load_bases_registry(bad)


def test_missing_primary_subtype_fails_startup_validation(tmp_path: Path):
    yaml_file = tmp_path / "missing_primary.yaml"
    yaml_file.write_text(
        """
bases:
  - id: base-x
    name: Base X
    latitude: 10.0
    longitude: 70.0
    fleet:
      drone:
        heavy_lift: 4
      personnel:
        medic: 5
""",
        encoding="utf-8",
    )
    reg = load_bases_registry(yaml_file)
    with pytest.raises(ValueError, match="quadcopter"):
        reg.validate_primary_subtypes("quadcopter", "medic")


def test_warn_on_s6_mismatch_reports_lower_capacity(tmp_path: Path, bases_yaml: Path):
    reg = load_bases_registry(bases_yaml)
    s6_yaml = tmp_path / "s6_resources.yaml"
    s6_yaml.write_text(
        """
bases:
  - id: base-delhi-01
    resources:
      - { type: drone, subtype: quadcopter, quantity: 99, availability: available }
""",
        encoding="utf-8",
    )
    warnings = warn_on_s6_mismatch(reg, s6_yaml)
    assert len(warnings) == 1
    assert "base-delhi-01:drone:quadcopter" in warnings[0]
