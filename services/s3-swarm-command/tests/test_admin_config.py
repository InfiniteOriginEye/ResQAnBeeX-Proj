"""Tests for S3 GET /api/v1/admin/config canonical static capacity endpoint."""

from app.fleet.registry import load_bases_registry


async def test_admin_config_returns_sorted_bases_and_matches_yaml(api_client, bases_yaml):
    # Open GET endpoint (no API key required)
    resp = await api_client.get("/api/v1/admin/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "bases.yaml"
    assert "config_version" in body

    reg = load_bases_registry(bases_yaml)
    expected_ids = [b.id for b in reg.all_bases()]
    actual_ids = [b["base_id"] for b in body["bases"]]
    assert actual_ids == expected_ids
    assert len(actual_ids) == 7

    for base_out, base_ref in zip(body["bases"], reg.all_bases(), strict=True):
        assert base_out["base_name"] == base_ref.name
        assert base_out["latitude"] == base_ref.latitude
        assert base_out["longitude"] == base_ref.longitude
        assert base_out["fleet"] == base_ref.fleet
        # Static capacity only (no reserved counts)
        assert "reserved_by_subtype" not in base_out


async def test_admin_config_empty_fleet_does_not_crash(api_client):
    from app.fleet.registry import BaseInfo, FleetRegistry

    app = api_client._transport.app
    orig = app.state.fleet_registry
    app.state.fleet_registry = FleetRegistry(
        {
            "base-empty-01": BaseInfo(
                id="base-empty-01",
                name="Empty Base",
                latitude=20.0,
                longitude=75.0,
                fleet={},
            )
        }
    )
    try:
        r = await api_client.get("/api/v1/admin/config")
        assert r.status_code == 200
        assert r.json()["bases"][0]["fleet"] == {}
    finally:
        app.state.fleet_registry = orig
