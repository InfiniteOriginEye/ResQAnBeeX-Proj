"""Tests for haversine great-circle distance helper."""

import pytest

from app.integration.distance import haversine_km


def test_haversine_zero_for_same_point():
    assert haversine_km(28.6139, 77.2090, 28.6139, 77.2090) == 0.0


def test_haversine_delhi_to_mumbai():
    dist = haversine_km(28.6139, 77.2090, 19.0760, 72.8777)
    assert dist == pytest.approx(1150.0, abs=10.0)


def test_haversine_is_symmetric():
    d_ab = haversine_km(28.6139, 77.2090, 19.0760, 72.8777)
    d_ba = haversine_km(19.0760, 72.8777, 28.6139, 77.2090)
    assert d_ab == pytest.approx(d_ba, abs=1e-9)
