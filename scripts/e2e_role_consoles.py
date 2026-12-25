"""Cross-console Phase 29 E2E verification script (6 phases).

Runs against the live service stack (Docker or local SQLite launchers).
"""

from __future__ import annotations

import os
import sys
import time
from datetime import UTC, datetime

import httpx

API_KEY = os.environ.get("RESQ_API_KEY", "dev-key-change-me")
S1 = os.environ.get("S1_URL", "http://127.0.0.1:18001")
S2 = os.environ.get("S2_URL", "http://127.0.0.1:18002")
S3 = os.environ.get("S3_URL", "http://127.0.0.1:18003")
S45 = os.environ.get("S45_URL", "http://127.0.0.1:18004")
S10 = os.environ.get("S10_URL", "http://127.0.0.1:18010")
FE = os.environ.get("FE_URL", "http://127.0.0.1:8000")


def _hdr(role: str | None = None) -> dict[str, str]:
    h = {"X-API-Key": API_KEY}
    if role is not None:
        h["X-Role"] = role
    return h


def main() -> int:
    with httpx.Client(timeout=10.0) as c:
        # Phase 1 — whoami
        dev = c.get(f"{S1}/api/v1/auth/whoami").json()
        assert dev["role"] == "DEV" and dev["is_dev"] is True
        missn = c.get(f"{S1}/api/v1/auth/whoami", headers=_hdr("SEOC-MISSN")).json()
        assert missn["modules"]["M3_APPROVAL"] == "F"
        duty = c.get(f"{S1}/api/v1/auth/whoami", headers=_hdr("SEOC-DUTY")).json()
        assert duty["modules"]["M3_APPROVAL"] == "R"
        swarm = c.get(f"{S1}/api/v1/auth/whoami", headers=_hdr("BC-SWARM")).json()
        assert swarm["modules"]["M4_SWARM_OPS"] == "F"
        rescue = c.get(f"{S1}/api/v1/auth/whoami", headers=_hdr("BC-RESCUE")).json()
        assert rescue["modules"]["M4_SWARM_OPS"] == "-"
        pol = c.get(f"{S1}/api/v1/auth/whoami", headers=_hdr("POL-112")).json()
        assert pol["modules"]["M1_INTAKE"] == "F"
        print("PASS Phase 1 — whoami across DEV + 5 primary roles")

        # Phase 2 — SEOC access patterns
        assert c.get(f"{S2}/api/v1/review/me", headers=_hdr("SEOC-MISSN")).json()["can_approve"] is True
        assert c.get(f"{S2}/api/v1/review/me", headers=_hdr("SEOC-DUTY")).json()["can_approve"] is False
        assert c.get(f"{S2}/api/v1/review/me", headers=_hdr("BC-SWARM")).json()["can_escalate"] is True
        assert c.get(f"{S10}/api/v1/analytics/summary", headers=_hdr("SEOC-MISSN")).status_code == 200
        print("PASS Phase 2 — SEOC capabilities + analytics")

        # Phase 3 — BC-SWARM lifecycle
        missions = c.get(f"{S3}/api/v1/missions?status=in_progress", headers=_hdr("BC-SWARM")).json().get("items", [])
        if missions:
            mid = missions[0]["id"]
            assert c.post(f"{S3}/api/v1/missions/{mid}/touch", headers=_hdr("BC-SWARM")).status_code == 200
            assert c.post(f"{S3}/api/v1/missions/{mid}/complete", headers=_hdr("POL-112")).status_code == 403
        print("PASS Phase 3 — BC-SWARM lifecycle + POL-112 403")

        # Phase 4 — POL-112 intake
        r = c.post(
            f"{S1}/api/v1/incidents",
            headers=_hdr("POL-112"),
            json={
                "source": "112",
                "source_event_id": f"E2E-P29-{int(time.time()*1000)}",
                "channel": "112",
                "incident_type": "flood",
                "severity": "medium",
                "title": "Phase 29 E2E 112 call",
                "description": "Smoke test",
                "latitude": 28.6139,
                "longitude": 77.209,
                "occurred_at": datetime.now(UTC).isoformat(),
            },
        )
        assert r.status_code == 201
        print("PASS Phase 4 — POL-112 intake")

        # Phase 5 — Cross-console data consistency
        assert c.get(f"{S3}/api/v1/fleet-state", headers=_hdr("BC-SWARM")).status_code == 200
        assert c.get(f"{S45}/api/v1/telemetry?limit=10", headers=_hdr("BC-SWARM")).status_code == 200
        assert c.get(f"{S3}/api/v1/missions", headers=_hdr("BC-RESCUE")).status_code == 403
        print("PASS Phase 5 — Cross-console permissions verified")

        # Phase 6 — Static asset checks
        assert c.get(f"{FE}/shared/console-nav.js").status_code == 200
        for p in [
            "/tier1-state-agencies/seoc-duty/index.html",
            "/tier1-state-agencies/seoc-duty/situation.html",
            "/tier2-district-camp/pol-112/intake-112.html",
            "/tier2-district-camp/bc-swarm/tactical.html",
            "/tier2-district-camp/bc-rescue/field.html",
        ]:
            resp = c.get(f"{FE}{p}")
            assert resp.status_code == 200, f"{p} -> {resp.status_code}"
            assert "data-module" in resp.text, f"{p} missing data-module"
        print("PASS Phase 6 — Console HTML & console-nav.js served")
    return 0


if __name__ == "__main__":
    sys.exit(main())
