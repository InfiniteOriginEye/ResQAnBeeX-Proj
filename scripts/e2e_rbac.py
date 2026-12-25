"""Cross-service Phase 27 RBAC enforcement E2E check against the 7 running services."""

from __future__ import annotations

import os
import sys

import httpx

API_KEY = os.environ.get("RESQ_API_KEY", "dev-key-change-me")
S1 = os.environ.get("S1_URL", "http://127.0.0.1:18001")
S3 = os.environ.get("S3_URL", "http://127.0.0.1:18003")
S45 = os.environ.get("S45_URL", "http://127.0.0.1:18004")
S6 = os.environ.get("S6_URL", "http://127.0.0.1:18006")
S8 = os.environ.get("S8_URL", "http://127.0.0.1:18008")
S9 = os.environ.get("S9_URL", "http://127.0.0.1:18009")
S10 = os.environ.get("S10_URL", "http://127.0.0.1:18010")


def _hdr(role: str | None = None) -> dict[str, str]:
    h = {"X-API-Key": API_KEY}
    if role is not None:
        h["X-Role"] = role
    return h


def main() -> int:
    passed = 0
    failed = 0

    def check(label: str, method: str, url: str, role: str | None, expected: int) -> None:
        nonlocal passed, failed
        with httpx.Client(timeout=5.0) as c:
            resp = c.request(method, url, headers=_hdr(role))
        ok = resp.status_code == expected
        if ok:
            passed += 1
            print(f"  PASS  {label} ({resp.status_code})")
        else:
            failed += 1
            print(
                f"  FAIL  {label}: got={resp.status_code} expected={expected} body={resp.text[:160]}"
            )

    # S1: M1_INTAKE
    check("S1 GET /incidents as POL-112", "GET", f"{S1}/api/v1/incidents", "POL-112", 200)
    check("S1 GET /incidents as BC-SWARM", "GET", f"{S1}/api/v1/incidents", "BC-SWARM", 403)
    check("S1 GET /incidents no X-Role (DEV)", "GET", f"{S1}/api/v1/incidents", None, 200)
    check("S1 GET /incidents bad X-Role", "GET", f"{S1}/api/v1/incidents", "BOGUS-ROLE", 400)

    # S9: M2_TRIAGE & M12_PLATFORM_ADMIN
    check("S9 GET /triage as SEOC-DUTY", "GET", f"{S9}/api/v1/triage", "SEOC-DUTY", 200)
    check("S9 GET /triage as POL-112", "GET", f"{S9}/api/v1/triage", "POL-112", 403)
    check(
        "S9 GET /admin/ml/versions as CDAC-ADMIN",
        "GET",
        f"{S9}/api/v1/admin/ml/versions",
        "CDAC-ADMIN",
        200,
    )
    check(
        "S9 GET /admin/ml/versions as SEOC-DUTY",
        "GET",
        f"{S9}/api/v1/admin/ml/versions",
        "SEOC-DUTY",
        403,
    )

    # S6: M2_TRIAGE, M4_SWARM_OPS, M12_PLATFORM_ADMIN
    check("S6 GET /dispatch as SEOC-DUTY", "GET", f"{S6}/api/v1/dispatch", "SEOC-DUTY", 200)
    check("S6 GET /bases as BC-SWARM", "GET", f"{S6}/api/v1/bases", "BC-SWARM", 200)
    check("S6 GET /bases as POL-112", "GET", f"{S6}/api/v1/bases", "POL-112", 403)
    check(
        "S6 POST /admin/config-drift/check as NDMA-APEX",
        "POST",
        f"{S6}/api/v1/admin/config-drift/check",
        "NDMA-APEX",
        403,
    )
    check(
        "S6 GET /admin/config-drift as NDMA-APEX",
        "GET",
        f"{S6}/api/v1/admin/config-drift",
        "NDMA-APEX",
        200,
    )

    # S3: M4_SWARM_OPS & M12_PLATFORM_ADMIN
    check("S3 GET /missions as BC-SWARM", "GET", f"{S3}/api/v1/missions", "BC-SWARM", 200)
    check("S3 GET /missions as POL-112", "GET", f"{S3}/api/v1/missions", "POL-112", 403)
    check(
        "S3 GET /admin/config as CDAC-ADMIN", "GET", f"{S3}/api/v1/admin/config", "CDAC-ADMIN", 200
    )
    check("S3 POST /admin/sweep as SEOC-DUTY", "POST", f"{S3}/api/v1/admin/sweep", "SEOC-DUTY", 403)

    # S8: M12_PLATFORM_ADMIN
    check(
        "S8 GET /subscriptions as CDAC-ADMIN",
        "GET",
        f"{S8}/api/v1/subscriptions",
        "CDAC-ADMIN",
        200,
    )
    check("S8 GET /subscriptions as BC-SWARM", "GET", f"{S8}/api/v1/subscriptions", "BC-SWARM", 403)
    check("S8 GET /deliveries as NDMA-APEX", "GET", f"{S8}/api/v1/deliveries", "NDMA-APEX", 200)

    # S10: M10_REPORTING_SITREP & M12_PLATFORM_ADMIN
    check(
        "S10 GET /analytics/summary as NDMA-MON",
        "GET",
        f"{S10}/api/v1/analytics/summary",
        "NDMA-MON",
        200,
    )
    check(
        "S10 GET /analytics/summary as POL-112",
        "GET",
        f"{S10}/api/v1/analytics/summary",
        "POL-112",
        403,
    )
    check(
        "S10 POST /admin/rollup/refresh as CDAC-ADMIN",
        "POST",
        f"{S10}/api/v1/admin/rollup/refresh",
        "CDAC-ADMIN",
        200,
    )
    check(
        "S10 POST /admin/rollup/refresh as NDMA-APEX",
        "POST",
        f"{S10}/api/v1/admin/rollup/refresh",
        "NDMA-APEX",
        403,
    )

    # S4/S5: M4_SWARM_OPS & M12_PLATFORM_ADMIN
    check("S45 GET /drones as DGCA-AUD", "GET", f"{S45}/api/v1/drones", "DGCA-AUD", 200)
    check("S45 GET /drones as POL-112", "GET", f"{S45}/api/v1/drones", "POL-112", 403)
    check("S45 GET /admin/dlq as CDAC-ADMIN", "GET", f"{S45}/api/v1/admin/dlq", "CDAC-ADMIN", 200)
    check("S45 GET /admin/dlq as BC-SWARM", "GET", f"{S45}/api/v1/admin/dlq", "BC-SWARM", 403)

    # Ops open
    for name, url in [
        ("S1", S1),
        ("S9", S9),
        ("S6", S6),
        ("S3", S3),
        ("S8", S8),
        ("S10", S10),
        ("S45", S45),
    ]:
        check(f"{name} GET /health (no headers)", "GET", f"{url}/health", None, 200)

    print(f"\nSUMMARY: passed={passed} failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
