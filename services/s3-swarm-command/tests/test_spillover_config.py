"""Tests for S3 spillover config parsing, validation, and /health exposure."""

import pytest

from app.config import Settings


def test_spillover_config_defaults_and_empty_dict():
    s = Settings()
    chains = s.resolved_spillover_chains()
    assert chains["drone"] == ["quadcopter", "heavy_lift"]
    assert chains["personnel"] == ["medic", "rescue_worker", "hazmat"]

    s_empty = Settings(S3_SPILLOVER_CHAINS="{}")
    assert s_empty.resolved_spillover_chains() == {
        "drone": ["quadcopter"],
        "personnel": ["medic"],
    }


def test_spillover_config_invalid_json_and_max_length():
    with pytest.raises(ValueError, match="Invalid S3_SPILLOVER_CHAINS JSON"):
        Settings(S3_SPILLOVER_CHAINS="{not json").resolved_spillover_chains()

    with pytest.raises(ValueError, match="exceeds S3_SPILLOVER_MAX_CHAIN_LENGTH"):
        Settings(
            S3_SPILLOVER_CHAINS='{"drone": ["a","b","c"]}',
            S3_SPILLOVER_MAX_CHAIN_LENGTH=2,
        ).resolved_spillover_chains()


def test_spillover_config_registry_warns_missing_subtype(full_registry):
    s = Settings(
        S3_SPILLOVER_CHAINS='{"drone": ["quadcopter", "nonexistent_drone"], "personnel": ["medic"]}'
    )
    chains = s.validate_spillover_against_registry(full_registry)
    assert "nonexistent_drone" in chains["drone"]


async def test_health_includes_spillover_block(api_client):
    r = await api_client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["spillover"]["enabled"] is True
    assert body["spillover"]["chains"]["drone"] == ["quadcopter", "heavy_lift"]
