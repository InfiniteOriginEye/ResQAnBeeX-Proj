"""Tests for config/triage_rules.yaml coverage, fallback, and fail-fast validation."""

from pathlib import Path

import pytest

from app.triage.rules import load_triage_rules

EXPECTED_S1_TYPES = [
    "flood",
    "flash_flood",
    "riverine_flood",
    "urban_flood",
    "landslide",
    "glof",
    "earthquake",
    "cyclone",
    "tsunami",
    "dam_breach",
    "building_collapse",
    "gas_leak",
    "industrial_gas_leak",
    "fire",
    "rail_accident",
    "transport_mass_casualty",
    "medical_emergency",
    "missing_person",
    "sos",
]


@pytest.mark.parametrize("incident_type", EXPECTED_S1_TYPES)
def test_all_19_s1_incident_types_have_explicit_rules(rules_path: Path, incident_type: str):
    rules = load_triage_rules(rules_path)
    matched_key, rule = rules.match(incident_type)
    assert matched_key == incident_type
    assert rule.triage_level in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}


def test_unknown_incident_type_falls_back_to_other(rules_path: Path):
    rules = load_triage_rules(rules_path)
    matched_key, rule = rules.match("meteor_strike")
    assert matched_key == "other"
    assert rule.triage_level == "MEDIUM"


def test_missing_rules_file_fails_fast(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_triage_rules(tmp_path / "does_not_exist.yaml")


def test_null_or_malformed_rules_file_fails_fast(tmp_path: Path):
    null_file = tmp_path / "empty.yaml"
    null_file.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        load_triage_rules(null_file)

    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("rules: [not_a_dict", encoding="utf-8")
    with pytest.raises(ValueError):
        load_triage_rules(bad_file)

    missing_sections = tmp_path / "incomplete.yaml"
    missing_sections.write_text('version: "1.0"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_triage_rules(missing_sections)
