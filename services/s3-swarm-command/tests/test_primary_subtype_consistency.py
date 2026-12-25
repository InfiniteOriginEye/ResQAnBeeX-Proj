"""Defensive tests verifying S3_PRIMARY_*_SUBTYPE matches spillover chain[0]."""

import pytest

from app.config import Settings


def test_primary_drone_mismatch_fails_validation():
    with pytest.raises(ValueError, match="S3_PRIMARY_DRONE_SUBTYPE"):
        Settings(
            S3_PRIMARY_DRONE_SUBTYPE="quadcopter",
            S3_SPILLOVER_CHAINS='{"drone": ["heavy_lift", "quadcopter"]}',
        ).resolved_spillover_chains()


def test_primary_personnel_mismatch_fails_validation():
    with pytest.raises(ValueError, match="S3_PRIMARY_PERSONNEL_SUBTYPE"):
        Settings(
            S3_PRIMARY_PERSONNEL_SUBTYPE="medic",
            S3_SPILLOVER_CHAINS='{"personnel": ["hazmat", "medic"]}',
        ).resolved_spillover_chains()
