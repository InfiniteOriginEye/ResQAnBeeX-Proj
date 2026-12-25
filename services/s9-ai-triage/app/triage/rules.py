"""Fail-fast loader and data structures for `config/triage_rules.yaml`."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

LEVEL_ORDER: tuple[str, ...] = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
LEVEL_RANK: dict[str, int] = {level: idx for idx, level in enumerate(LEVEL_ORDER)}
ALLOWED_TIERS = frozenset({"local", "district", "state", "national"})
ALLOWED_SEVERITIES = frozenset({"low", "medium", "high", "critical"})


@dataclass(frozen=True)
class TriageRule:
    triage_level: str
    response_tier: str
    priority_base: int
    estimated_response_minutes: int
    drones_min: int
    drones_max: int
    personnel_min: int
    personnel_max: int
    equipment: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AffectedThreshold:
    min_people: int
    boost: int
    triage_level_bump: bool


@dataclass(frozen=True)
class TriageModifiers:
    severity_floor: dict[str, int]
    recent_boost: int
    affected_people_thresholds: tuple[AffectedThreshold, ...]


@dataclass(frozen=True)
class TriageRules:
    version: str
    defaults: TriageRule
    rules: dict[str, TriageRule]
    modifiers: TriageModifiers

    def match(self, incident_type: str) -> tuple[str, TriageRule]:
        key = incident_type.strip().lower().replace(" ", "_")
        if key in self.rules:
            return key, self.rules[key]
        if "other" in self.rules:
            return "other", self.rules["other"]
        return "other", self.defaults


def _parse_rule(name: str, raw: Any) -> TriageRule:
    if not isinstance(raw, dict):
        raise ValueError(f"Rule '{name}' must be a mapping")

    triage_level = str(raw.get("triage_level", "")).strip().upper()
    if triage_level not in LEVEL_RANK:
        raise ValueError(f"Rule '{name}' has invalid triage_level: {triage_level!r}")

    response_tier = str(raw.get("response_tier", "")).strip().lower()
    if response_tier not in ALLOWED_TIERS:
        raise ValueError(f"Rule '{name}' has invalid response_tier: {response_tier!r}")

    try:
        priority_base = int(raw["priority_base"])
        est_minutes = int(raw["estimated_response_minutes"])
        drones_min = int(raw["drones_min"])
        drones_max = int(raw["drones_max"])
        personnel_min = int(raw["personnel_min"])
        personnel_max = int(raw["personnel_max"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Rule '{name}' is missing or has invalid numeric field: {exc}") from exc

    if not (0 <= priority_base <= 100):
        raise ValueError(f"Rule '{name}' priority_base must be 0..100")
    if est_minutes < 1:
        raise ValueError(f"Rule '{name}' estimated_response_minutes must be >= 1")
    if drones_min < 0 or drones_max < drones_min:
        raise ValueError(f"Rule '{name}' has invalid drones range {drones_min}..{drones_max}")
    if personnel_min < 0 or personnel_max < personnel_min:
        raise ValueError(
            f"Rule '{name}' has invalid personnel range {personnel_min}..{personnel_max}"
        )

    raw_eq = raw.get("equipment", [])
    if not isinstance(raw_eq, list) or not all(isinstance(item, str) for item in raw_eq):
        raise ValueError(f"Rule '{name}' equipment must be a list of strings")

    return TriageRule(
        triage_level=triage_level,
        response_tier=response_tier,
        priority_base=priority_base,
        estimated_response_minutes=est_minutes,
        drones_min=drones_min,
        drones_max=drones_max,
        personnel_min=personnel_min,
        personnel_max=personnel_max,
        equipment=tuple(raw_eq),
    )


def _parse_modifiers(raw: Any) -> TriageModifiers:
    if not isinstance(raw, dict):
        raise ValueError("modifiers section must be a mapping")

    raw_sev = raw.get("severity_floor")
    if not isinstance(raw_sev, dict):
        raise ValueError("modifiers.severity_floor must be a mapping")
    severity_floor: dict[str, int] = {}
    for sev_key, boost in raw_sev.items():
        norm_key = str(sev_key).strip().lower()
        if norm_key not in ALLOWED_SEVERITIES:
            raise ValueError(f"Invalid severity_floor key: {sev_key!r}")
        severity_floor[norm_key] = int(boost)

    recent_boost = int(raw.get("recent_boost", 0))

    raw_thresholds = raw.get("affected_people_thresholds", [])
    if not isinstance(raw_thresholds, list):
        raise ValueError("modifiers.affected_people_thresholds must be a list")

    thresholds: list[AffectedThreshold] = []
    for item in raw_thresholds:
        if not isinstance(item, dict) or "min" not in item or "boost" not in item:
            raise ValueError("Each affected_people_thresholds entry needs 'min' and 'boost'")
        thresholds.append(
            AffectedThreshold(
                min_people=int(item["min"]),
                boost=int(item["boost"]),
                triage_level_bump=bool(item.get("triage_level_bump", False)),
            )
        )
    thresholds.sort(key=lambda t: t.min_people)

    return TriageModifiers(
        severity_floor=severity_floor,
        recent_boost=recent_boost,
        affected_people_thresholds=tuple(thresholds),
    )


def load_triage_rules(path: str | Path) -> TriageRules:
    """Load and validate triage rules YAML, failing fast on missing or malformed config."""
    rules_file = Path(path)
    if not rules_file.exists():
        raise FileNotFoundError(f"Triage rules file not found: {rules_file}")

    try:
        data = yaml.safe_load(rules_file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed triage rules YAML: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Triage rules YAML root must be a mapping")

    version = str(data.get("version", "")).strip()
    if not version:
        raise ValueError("Triage rules YAML must declare a non-empty 'version'")

    defaults = _parse_rule("defaults", data.get("defaults"))

    raw_rules = data.get("rules")
    if not isinstance(raw_rules, dict) or not raw_rules:
        raise ValueError("Triage rules YAML must contain a non-empty 'rules' mapping")
    parsed_rules = {
        str(key).strip().lower().replace(" ", "_"): _parse_rule(str(key), val)
        for key, val in raw_rules.items()
    }

    modifiers = _parse_modifiers(data.get("modifiers"))
    return TriageRules(version=version, defaults=defaults, rules=parsed_rules, modifiers=modifiers)
