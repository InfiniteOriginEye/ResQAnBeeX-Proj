"""Tests for TriageEngine modifiers, clamping, resources, and raise-only ML hook."""

import uuid
from pathlib import Path

from app.triage.engine import TriageEngine
from app.triage.rules import load_triage_rules


class _OverrideMLHook:
    def __init__(self, payload: dict | None) -> None:
        self._payload = payload

    async def classify(self, _incident: dict) -> dict | None:
        return self._payload


async def test_flood_low_not_recent_baseline(rules_path: Path):
    engine = TriageEngine(load_triage_rules(rules_path))
    result = await engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "low",
            "is_recent": False,
            "metadata_json": {},
        }
    )
    assert result["triage_level"] == "HIGH"
    assert result["priority_score"] == 70
    assert result["triage_method"] == "rules"
    assert result["rule_matched"] == "flood"
    assert result["resource_requirements"]["drones"] == 3
    assert result["resource_requirements"]["personnel"] == 7
    assert isinstance(result["id"], uuid.UUID)
    assert isinstance(result["incident_id"], uuid.UUID)


async def test_flood_critical_clamps_and_boosts(rules_path: Path):
    engine = TriageEngine(load_triage_rules(rules_path))
    result = await engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "critical",
            "is_recent": False,
            "metadata_json": {},
        }
    )
    assert result["triage_level"] == "CRITICAL"
    assert result["priority_score"] == 95


async def test_recent_boost_adds_10(rules_path: Path):
    engine = TriageEngine(load_triage_rules(rules_path))
    result = await engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "low",
            "is_recent": True,
            "metadata_json": {},
        }
    )
    assert result["priority_score"] == 80


async def test_affected_people_500_boosts_and_bumps_level_and_uses_max_resources(rules_path: Path):
    engine = TriageEngine(load_triage_rules(rules_path))
    result = await engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "low",
            "is_recent": False,
            "metadata_json": {"affected_people_estimate": 500},
        }
    )
    assert result["priority_score"] == 100  # 70 + 30
    assert result["triage_level"] == "CRITICAL"  # bumped HIGH -> CRITICAL
    assert result["resource_requirements"]["drones"] == 4
    assert result["resource_requirements"]["personnel"] == 10


async def test_ml_hook_raise_only_and_hybrid_method(rules_path: Path):
    rules = load_triage_rules(rules_path)
    # Raising by priority_score or triage_level produces "hybrid"
    raising_engine = TriageEngine(rules, ml_hook=_OverrideMLHook({"priority_score": 99}))
    raised = await raising_engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "low",
            "is_recent": False,
            "metadata_json": {},
        }
    )
    assert raised["priority_score"] == 99
    assert raised["triage_method"] == "hybrid"

    # Lowering is rejected and stays "rules" per Phase 15 merge policy
    lowering_engine = TriageEngine(
        rules, ml_hook=_OverrideMLHook({"priority_score": 10, "triage_level": "LOW"})
    )
    lowered = await lowering_engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "low",
            "is_recent": False,
            "metadata_json": {},
        }
    )
    # Rules floor wins — ML may never downgrade
    assert lowered["priority_score"] == 70
    assert lowered["triage_level"] == "HIGH"
    assert lowered["triage_method"] == "rules"

    # Returning None (ML skipped/disabled/low-confidence) keeps "rules"
    null_engine = TriageEngine(rules, ml_hook=_OverrideMLHook(None))
    skipped = await null_engine.run(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "flood",
            "severity": "low",
            "is_recent": False,
            "metadata_json": {},
        }
    )
    assert skipped["triage_level"] == "HIGH"
    assert skipped["triage_method"] == "rules"
