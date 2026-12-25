"""Shared feature extraction for BOTH offline training and online S9 inference."""

from datetime import UTC, datetime
from typing import Any

import pandas as pd

KEYWORD_VOCABULARY: tuple[str, ...] = (
    "night",
    "dawn",
    "rush_hour",
    "weekend",
    "multiple",
    "casualty",
    "elderly",
    "children",
    "sos",
    "gas",
    "hazmat",
    "water",
    "structural",
    "industrial",
    "remote",
    "crowded",
    "isolated",
)

REGIONS: tuple[str, ...] = ("north", "south", "east", "west", "central")

CATEGORICAL_COLUMNS: tuple[str, ...] = (
    "incident_type",
    "severity",
    "source",
    "channel",
    "region",
)

NUMERIC_COLUMNS: tuple[str, ...] = (
    "hour_of_day",
    "day_of_week",
    "affected_people_estimate",
)


def parse_hour_of_day(occurred_at: Any) -> int:
    """Parse ISO8601 string or datetime into UTC hour (0..23); fallback 12."""
    dt = _parse_datetime(occurred_at)
    return dt.hour if dt is not None else 12


def parse_day_of_week(occurred_at: Any) -> int:
    """Parse ISO8601 string or datetime into UTC weekday (0=Monday..6=Sunday); fallback 0."""
    dt = _parse_datetime(occurred_at)
    return dt.weekday() if dt is not None else 0


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        except ValueError:
            return None
    return None


def extract_affected_people(incident: dict[str, Any]) -> int:
    metadata = incident.get("metadata_json")
    if isinstance(metadata, dict) and "affected_people_estimate" in metadata:
        raw = metadata.get("affected_people_estimate")
    else:
        raw = incident.get("affected_people_estimate", 0)
    try:
        return max(0, min(10_000, int(raw or 0)))
    except (TypeError, ValueError):
        return 0


def extract_keywords(description: Any, vocabulary: tuple[str, ...] | list[str]) -> str:
    """Return sorted semicolon-separated lowercase vocabulary tokens found in description."""
    if not description or not isinstance(description, str):
        return ""
    lowered = description.lower()
    found = sorted(token for token in vocabulary if token.lower() in lowered)
    return ";".join(found)


def classify_region(latitude: Any, longitude: Any) -> str:
    """Deterministic coarse region bucket for India coordinates.

    Priority rule (all 5 regions reachable):
      1. lat > 25   -> north  (e.g. Delhi 28.6, 77.2)
      2. lat <= 20  -> south  (e.g. Mumbai 19.0, 72.8)
      3. lon > 85   -> east   (e.g. Kolkata 22.5, 88.4)
      4. lon < 75   -> west   (e.g. Ahmedabad 23.0, 72.5)
      5. otherwise  -> central
    """
    try:
        if latitude is None or longitude is None:
            return "central"
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return "central"

    if lat > 25.0:
        return "north"
    if lat <= 20.0:
        return "south"
    if lon > 85.0:
        return "east"
    if lon < 75.0:
        return "west"
    return "central"


def extract_features(
    incident: dict[str, Any], meta: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Extract a deterministic feature dict from an incident dict."""
    vocab = (
        list(meta["keyword_vocabulary"])
        if meta and isinstance(meta.get("keyword_vocabulary"), list)
        else list(KEYWORD_VOCABULARY)
    )
    inc_type = str(incident.get("incident_type") or "other").strip().lower().replace(" ", "_")
    severity = str(incident.get("severity") or "medium").strip().lower()
    source = str(incident.get("source") or "manual").strip().lower()
    channel = str(incident.get("channel") or source or "manual").strip().lower()
    return {
        "incident_type": inc_type,
        "severity": severity,
        "source": source,
        "channel": channel,
        "hour_of_day": parse_hour_of_day(incident.get("occurred_at")),
        "day_of_week": parse_day_of_week(incident.get("occurred_at")),
        "affected_people_estimate": extract_affected_people(incident),
        "description_keywords": extract_keywords(incident.get("description", ""), vocab),
        "region": classify_region(incident.get("latitude"), incident.get("longitude")),
    }


def expand_keyword_columns(
    df: pd.DataFrame, vocabulary: list[str] | tuple[str, ...]
) -> pd.DataFrame:
    """Expand semicolon-separated description_keywords into fixed boolean kw_* columns."""
    out = df.copy()
    series = out["description_keywords"].fillna("").astype(str)
    token_sets = series.apply(
        lambda val: {tok.strip().lower() for tok in val.split(";") if tok.strip()}
    )
    for token in vocabulary:
        out[f"kw_{token}"] = token_sets.apply(lambda s, t=token: 1 if t in s else 0)
    return out.drop(columns=["description_keywords"])
