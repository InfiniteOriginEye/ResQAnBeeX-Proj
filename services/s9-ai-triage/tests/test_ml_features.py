"""Tests for shared ML feature extraction (all 5 regions, keywords, timestamps, determinism)."""

from datetime import UTC, datetime

from app.ml.features import (
    KEYWORD_VOCABULARY,
    classify_region,
    expand_keyword_columns,
    extract_features,
    extract_keywords,
    parse_day_of_week,
    parse_hour_of_day,
)


def test_classify_region_all_five_buckets():
    assert classify_region(28.6139, 77.2090) == "north"  # Delhi
    assert classify_region(19.0760, 72.8777) == "south"  # Mumbai
    assert classify_region(22.5726, 88.3639) == "east"  # Kolkata
    assert classify_region(23.0225, 72.5714) == "west"  # Ahmedabad
    assert classify_region(23.2599, 77.4126) == "central"  # Bhopal
    assert classify_region(None, None) == "central"
    assert classify_region("bad", "coords") == "central"


def test_extract_keywords_sorted_and_case_insensitive():
    text = "Night FLOOD with ELDERLY and children near WATER; multiple casualty reported."
    result = extract_keywords(text, KEYWORD_VOCABULARY)
    assert result == "casualty;children;elderly;multiple;night;water"
    assert extract_keywords("", KEYWORD_VOCABULARY) == ""
    assert extract_keywords(None, KEYWORD_VOCABULARY) == ""


def test_parse_timestamps_and_fallbacks():
    iso = "2026-12-25T23:15:00Z"  # Friday UTC
    assert parse_hour_of_day(iso) == 23
    assert parse_day_of_week(iso) == 4
    dt = datetime(2026, 12, 26, 6, 30, tzinfo=UTC)  # Saturday UTC
    assert parse_hour_of_day(dt) == 6
    assert parse_day_of_week(dt) == 5
    # Fallback values for missing/invalid timestamps
    assert parse_hour_of_day(None) == 12
    assert parse_hour_of_day("not-a-timestamp") == 12
    assert parse_day_of_week(None) == 0


def test_extract_features_deterministic_and_expand_keywords():
    import pandas as pd

    incident = {
        "incident_type": "Flash Flood",
        "severity": "HIGH",
        "source": "112",
        "channel": "erss_webhook",
        "occurred_at": "2026-12-25T02:00:00Z",
        "description": "Night rush_hour water rising near crowded bridge",
        "latitude": 28.6,
        "longitude": 77.2,
        "metadata_json": {"affected_people_estimate": 120},
    }
    f1 = extract_features(incident)
    f2 = extract_features(incident)
    assert f1 == f2
    assert f1["incident_type"] == "flash_flood"
    assert f1["severity"] == "high"
    assert f1["region"] == "north"
    assert f1["hour_of_day"] == 2
    assert f1["affected_people_estimate"] == 120
    assert "night" in f1["description_keywords"]
    assert "crowded" in f1["description_keywords"]

    df = expand_keyword_columns(pd.DataFrame([f1]), KEYWORD_VOCABULARY)
    assert "description_keywords" not in df.columns
    assert int(df.loc[0, "kw_night"]) == 1
    assert int(df.loc[0, "kw_crowded"]) == 1
    assert int(df.loc[0, "kw_water"]) == 1
    assert int(df.loc[0, "kw_gas"]) == 0
