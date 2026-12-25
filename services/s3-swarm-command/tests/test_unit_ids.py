"""Tests for 4-digit zero-padded deterministic unit ID synthesis and parsing."""

import pytest

from app.fleet.unit_ids import parse_unit_id, synthesize_unit_id


def test_synthesize_and_roundtrip_four_digit_indices():
    assert synthesize_unit_id("base-delhi-01", "drone", "quadcopter", 1) == (
        "base-delhi-01:drone:quadcopter:0001"
    )
    assert synthesize_unit_id("base-delhi-01", "drone", "quadcopter", 999) == (
        "base-delhi-01:drone:quadcopter:0999"
    )
    assert synthesize_unit_id("base-delhi-01", "drone", "quadcopter", 1000) == (
        "base-delhi-01:drone:quadcopter:1000"
    )
    uid = synthesize_unit_id("base-delhi-01", "equipment", "water_pump", 12)
    assert parse_unit_id(uid) == ("base-delhi-01", "equipment", "water_pump", 12)


def test_synthesize_deterministic_and_bounds():
    assert synthesize_unit_id("b1", "drone", "quadcopter", 7) == synthesize_unit_id(
        "b1", "drone", "quadcopter", 7
    )
    with pytest.raises(ValueError):
        synthesize_unit_id("b1", "drone", "quadcopter", 0)
    with pytest.raises(ValueError):
        synthesize_unit_id("b1", "drone", "quadcopter", 10000)
