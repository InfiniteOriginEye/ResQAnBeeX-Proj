"""Unit tests for deterministic enrichment rules and geohash encoding."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.enrich import enrich_incident, load_enrichment_rules
from app.geohash import encode_geohash
from app.schemas import SeverityEnum


def test_flood_raises_severity_floor_to_high(rules_path: Path):
    rules = load_enrichment_rules(rules_path)
    now = datetime.now(UTC)
    result = enrich_incident(
        incident_type="flood",
        incoming_severity=SeverityEnum.LOW,
        latitude=11.528,
        longitude=76.1685,
        occurred_at=now - timedelta(minutes=10),
        ingested_at=now,
        rules=rules,
    )
    assert result.severity == SeverityEnum.HIGH
    assert len(result.geohash) == 7
    assert result.is_recent is True


def test_higher_incoming_severity_is_never_downgraded(rules_path: Path):
    rules = load_enrichment_rules(rules_path)
    now = datetime.now(UTC)
    result = enrich_incident(
        incident_type="flood",
        incoming_severity=SeverityEnum.CRITICAL,
        latitude=11.528,
        longitude=76.1685,
        occurred_at=now - timedelta(hours=3),
        ingested_at=now,
        rules=rules,
        recency_window_seconds=3600,
    )
    assert result.severity == SeverityEnum.CRITICAL
    assert result.is_recent is False


def test_gas_leak_raises_to_critical(rules_path: Path):
    rules = load_enrichment_rules(rules_path)
    now = datetime.now(UTC)
    result = enrich_incident(
        incident_type="gas_leak",
        incoming_severity=SeverityEnum.MEDIUM,
        latitude=28.628,
        longitude=77.2785,
        occurred_at=now,
        ingested_at=now,
        rules=rules,
    )
    assert result.severity == SeverityEnum.CRITICAL


def test_geohash_is_deterministic():
    gh1 = encode_geohash(11.528, 76.1685, precision=7)
    gh2 = encode_geohash(11.528, 76.1685, precision=7)
    assert gh1 == gh2 == "tdn1t68"
    assert len(gh1) == 7
    # Canonical Wikipedia reference vector: (42.6, -5.6) -> "ezs42"
    assert encode_geohash(42.6, -5.6, precision=5) == "ezs42"


def test_malformed_rules_yaml_fails_fast(tmp_path: Path):
    bad_file = tmp_path / "bad_rules.yaml"
    bad_file.write_text("version: '1.0'\nseverity_floors:\n  flood: extreme_invalid\n", "utf-8")
    with pytest.raises(ValueError, match="Unknown severity"):
        load_enrichment_rules(bad_file)


def test_missing_rules_file_fails_fast(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_enrichment_rules(tmp_path / "does_not_exist.yaml")
