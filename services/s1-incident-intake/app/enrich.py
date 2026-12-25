"""Deterministic rules-based incident enrichment (severity floor, geohash, recency)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from app.geohash import encode_geohash
from app.schemas import SeverityEnum

SEVERITY_ORDER: dict[SeverityEnum, int] = {
    SeverityEnum.LOW: 0,
    SeverityEnum.MEDIUM: 1,
    SeverityEnum.HIGH: 2,
    SeverityEnum.CRITICAL: 3,
}


@dataclass(frozen=True)
class EnrichmentRules:
    version: str
    default_floor: SeverityEnum
    severity_floors: dict[str, SeverityEnum]


@dataclass(frozen=True)
class EnrichmentResult:
    severity: SeverityEnum
    geohash: str
    is_recent: bool


def _parse_severity(raw: object, context: str) -> SeverityEnum:
    if not isinstance(raw, str):
        raise ValueError(f"Invalid severity in {context}: expected string, got {type(raw)}")
    try:
        return SeverityEnum(raw.strip().lower())
    except ValueError as exc:
        raise ValueError(f"Unknown severity '{raw}' in {context}") from exc


def load_enrichment_rules(rules_path: str | Path) -> EnrichmentRules:
    """Load and validate enrichment_rules.yaml. Fails fast if missing or malformed."""
    path = Path(rules_path)
    if not path.is_file():
        raise FileNotFoundError(f"Enrichment rules file not found: {path}")

    with path.open("r", encoding="utf-8") as fh:
        raw_data = yaml.safe_load(fh)

    if not isinstance(raw_data, dict):
        raise ValueError(f"Enrichment rules must be a YAML mapping: {path}")

    if "severity_floors" not in raw_data or not isinstance(raw_data["severity_floors"], dict):
        raise ValueError("Enrichment rules must contain a 'severity_floors' mapping")

    version = str(raw_data.get("version", "")).strip()
    if not version:
        raise ValueError("Enrichment rules must declare a non-empty 'version'")

    default_floor = _parse_severity(raw_data.get("default_floor", "low"), "default_floor")

    floors: dict[str, SeverityEnum] = {}
    for raw_type, raw_sev in raw_data["severity_floors"].items():
        if not isinstance(raw_type, str) or not raw_type.strip():
            raise ValueError(f"Invalid incident type key in severity_floors: {raw_type!r}")
        key = raw_type.strip().lower().replace(" ", "_")
        floors[key] = _parse_severity(raw_sev, f"severity_floors.{key}")

    return EnrichmentRules(version=version, default_floor=default_floor, severity_floors=floors)


def enrich_incident(
    *,
    incident_type: str,
    incoming_severity: SeverityEnum,
    latitude: float,
    longitude: float,
    occurred_at: datetime,
    ingested_at: datetime,
    rules: EnrichmentRules,
    geohash_precision: int = 7,
    recency_window_seconds: int = 3600,
) -> EnrichmentResult:
    """Deterministically apply severity floor, compute geohash, and set recency flag."""
    normalized_type = incident_type.strip().lower().replace(" ", "_")
    floor = rules.severity_floors.get(normalized_type, rules.default_floor)

    effective_severity = (
        floor if SEVERITY_ORDER[floor] > SEVERITY_ORDER[incoming_severity] else incoming_severity
    )

    geohash = encode_geohash(latitude, longitude, precision=geohash_precision)

    occ_utc = (
        occurred_at.replace(tzinfo=UTC)
        if occurred_at.tzinfo is None
        else occurred_at.astimezone(UTC)
    )
    ing_utc = (
        ingested_at.replace(tzinfo=UTC)
        if ingested_at.tzinfo is None
        else ingested_at.astimezone(UTC)
    )
    age_seconds = (ing_utc - occ_utc).total_seconds()
    is_recent = 0 <= age_seconds <= recency_window_seconds

    return EnrichmentResult(
        severity=effective_severity,
        geohash=geohash,
        is_recent=is_recent,
    )
