"""Tests for S6 config drift REST endpoints (GET open, POST X-API-Key & 503 on error)."""

from app.clients.s1_client import FetchFailed
from app.config_drift import reset_config_drift_state
from app.schemas import S3BaseConfig, S3ConfigResponse
from tests.conftest import FakeS3Client

HEADERS = {"X-API-Key": "dev-key-change-me"}


async def test_config_drift_api_get_and_post_check(api_client):
    reset_config_drift_state()
    app = api_client._transport.app

    # Open GET works before any check
    g0 = await api_client.get("/api/v1/admin/config-drift")
    assert g0.status_code == 200
    assert g0.json()["drifted"] is False

    # POST requires API key
    assert (await api_client.post("/api/v1/admin/config-drift/check")).status_code == 401
    bad = await api_client.post("/api/v1/admin/config-drift/check", headers={"X-API-Key": "wrong"})
    assert bad.status_code == 401

    # Drift detected via POST /check
    app.state.s3_client = FakeS3Client(
        config_response=S3ConfigResponse(
            bases=[S3BaseConfig(base_id="base-delhi-01", fleet={"drone": {"quadcopter": 99}})]
        )
    )
    r = await api_client.post("/api/v1/admin/config-drift/check", headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["drifted"] is True
    assert any(i["drift_type"] == "quantity_mismatch" for i in r.json()["items"])

    # GET reflects latest report
    g1 = await api_client.get("/api/v1/admin/config-drift")
    assert g1.status_code == 200 and g1.json()["drifted"] is True

    # S3 down -> 503
    app.state.s3_client = FakeS3Client(raise_exc=FetchFailed("unreachable"))
    r_err = await api_client.post("/api/v1/admin/config-drift/check", headers=HEADERS)
    assert r_err.status_code == 503
