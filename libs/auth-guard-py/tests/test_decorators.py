"""Unit tests for FastAPI `authorize()` dependency and `@requires()` decorator."""

import logging

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auth_guard import (
    AccessLevel,
    ModuleCode,
    RoleCode,
    authorize,
    requires,
)


def _make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/dep-read")
    async def dep_read(
        role: RoleCode = Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.READ)),
    ):
        return {"role": role.value}

    @app.post("/dep-write/{item_id}")
    async def dep_write(
        item_id: str,
        body: dict,
        role: RoleCode = Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.WRITE)),
    ):
        return {"item_id": item_id, "role": role.value, "echo": body}

    @app.get("/dec-read")
    @requires(ModuleCode.M4_SWARM_OPS, AccessLevel.READ)
    async def dec_read():
        return {"ok": True}

    @app.post("/dec-write/{mission_id}")
    @requires(ModuleCode.M4_SWARM_OPS, AccessLevel.WRITE)
    async def dec_write(
        mission_id: str,
        role: RoleCode = Depends(authorize(ModuleCode.M4_SWARM_OPS, AccessLevel.READ)),
    ):
        return {"mission_id": mission_id, "role": role.value}

    @app.get("/admin-only")
    async def admin_only(
        role: RoleCode = Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ):
        return {"role": role.value}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app


def test_missing_role_defaults_to_dev_and_logs_warning(caplog):
    client = TestClient(_make_app())
    with caplog.at_level(logging.WARNING):
        r = client.get("/admin-only")
    assert r.status_code == 200
    assert r.json() == {"role": "DEV"}
    assert "auth.role_missing_defaulting_dev" in caplog.text


def test_unknown_role_returns_400():
    client = TestClient(_make_app())
    r = client.get("/dep-read", headers={"X-Role": "NOT-A-ROLE"})
    assert r.status_code == 400
    assert "Unknown role" in r.json()["detail"]


def test_authorize_dependency_allows_and_denies():
    client = TestClient(_make_app())

    # POL-112 has FULL on M1_INTAKE
    assert (
        client.post("/dep-write/abc", json={"x": 1}, headers={"X-Role": "POL-112"}).status_code
        == 200
    )
    # NDMA-MON has READ on M1_INTAKE -> GET ok, POST 403
    assert client.get("/dep-read", headers={"X-Role": "NDMA-MON"}).status_code == 200
    r = client.post("/dep-write/abc", json={"x": 1}, headers={"X-Role": "NDMA-MON"})
    assert r.status_code == 403
    assert r.json()["detail"] == {
        "error": "insufficient_permission",
        "role": "NDMA-MON",
        "module": "M1_INTAKE",
        "required_level": "W",
    }
    # BC-SWARM has NONE on M1_INTAKE -> GET 403
    assert client.get("/dep-read", headers={"X-Role": "BC-SWARM"}).status_code == 403


def test_requires_decorator_allows_and_denies():
    client = TestClient(_make_app())

    # BC-SWARM has FULL on M4_SWARM_OPS
    assert client.get("/dec-read", headers={"X-Role": "BC-SWARM"}).status_code == 200
    r = client.post("/dec-write/m1", headers={"X-Role": "BC-SWARM"})
    assert r.status_code == 200
    assert r.json() == {"mission_id": "m1", "role": "BC-SWARM"}

    # DGCA-AUD has READ on M4_SWARM_OPS -> GET ok, POST 403
    assert client.get("/dec-read", headers={"X-Role": "DGCA-AUD"}).status_code == 200
    assert client.post("/dec-write/m1", headers={"X-Role": "DGCA-AUD"}).status_code == 403

    # POL-112 has NONE on M4_SWARM_OPS -> GET 403
    assert client.get("/dec-read", headers={"X-Role": "POL-112"}).status_code == 403


def test_admin_endpoint_enforcement():
    client = TestClient(_make_app())
    assert client.get("/admin-only", headers={"X-Role": "CDAC-ADMIN"}).status_code == 200
    assert client.get("/admin-only", headers={"X-Role": "NIC-INFRA"}).status_code == 200
    # NDMA-APEX has READ (not WRITE) on M12_PLATFORM_ADMIN per TS matrix
    assert client.get("/admin-only", headers={"X-Role": "NDMA-APEX"}).status_code == 403
    assert client.get("/admin-only", headers={"X-Role": "SEOC-DUTY"}).status_code == 403


def test_health_open_without_headers():
    client = TestClient(_make_app())
    assert client.get("/health").status_code == 200


def test_requires_sets_rbac_metadata_attrs():
    app = _make_app()
    dec_read_route = next(r for r in app.routes if getattr(r, "path", None) == "/dec-read")
    assert dec_read_route.endpoint.__rbac_module__ == ModuleCode.M4_SWARM_OPS
    assert dec_read_route.endpoint.__rbac_level__ == AccessLevel.READ
