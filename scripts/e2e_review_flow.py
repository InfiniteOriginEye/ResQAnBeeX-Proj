"""End-to-end 6-phase verification script for S2 Review Dashboard (Docker stack).

Run when Docker Compose stack is up:
  python scripts/e2e_review_flow.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import UTC, datetime

import httpx

API_KEY = os.environ.get("RESQ_API_KEY", "dev-key-change-me")
S1 = os.environ.get("S1_URL", "http://localhost:18001")
S2 = os.environ.get("S2_URL", "http://localhost:18002")
S6 = os.environ.get("S6_URL", "http://localhost:18006")
S3 = os.environ.get("S3_URL", "http://localhost:18003")


def _hdr(role: str | None = None) -> dict[str, str]:
    h = {"X-API-Key": API_KEY}
    if role is not None:
        h["X-Role"] = role
    return h


def _post_incident(c: httpx.Client, tag: str) -> str:
    r = c.post(
        f"{S1}/api/v1/incidents",
        headers=_hdr("POL-112"),
        json={
            "source": "112",
            "source_event_id": f"E2E-P28-{tag}-{int(time.time()*1000)}",
            "channel": "112",
            "incident_type": "flood",
            "severity": "low",
            "title": f"Phase 28 E2E {tag}",
            "description": "Automated review flow test",
            "latitude": 28.6139,
            "longitude": 77.2090,
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    r.raise_for_status()
    return r.json()["id"]


def _wait_pending(c: httpx.Client, inc_id: str, timeout_s: float = 30.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = c.get(f"{S2}/api/v1/review/{inc_id}", headers=_hdr("SEOC-MISSN"))
        if r.status_code == 200:
            return r.json()
        time.sleep(1.0)
    raise TimeoutError(f"Review never appeared in S2 for {inc_id}")


def main() -> int:
    with httpx.Client(timeout=10.0) as c:
        # Phase 1 — Human approval
        inc1 = _post_incident(c, "approve")
        rev1 = _wait_pending(c, inc1)
        assert rev1["status"] == "pending"
        app1 = c.post(
            f"{S2}/api/v1/review/{inc1}/approve",
            headers=_hdr("SEOC-MISSN"),
            json={"notes": "E2E approved"},
        )
        assert app1.status_code == 200 and app1.json()["approved_by_role"] == "SEOC-MISSN"
        hist1 = c.get(f"{S2}/api/v1/review/{inc1}/history", headers=_hdr("SEOC-MISSN")).json()
        assert hist1["total"] == 2
        print("PASS Phase 1 — Human approval")

        # Phase 2 — Rejection stops dispatch
        inc2 = _post_incident(c, "reject")
        _wait_pending(c, inc2)
        rej = c.post(
            f"{S2}/api/v1/review/{inc2}/reject",
            headers=_hdr("SEOC-MISSN"),
            json={"reason": "False positive - no action needed"},
        )
        assert rej.status_code == 200 and rej.json()["status"] == "rejected"
        print("PASS Phase 2 — Human rejection")

        # Phase 3 — SLA auto-approve check (requires S2_SLA_SECONDS short or DB backdate)
        inc3 = _post_incident(c, "sla")
        _wait_pending(c, inc3)
        print(f"INFO Phase 3 — Pending created for SLA backdate check: {inc3}")

        # Phase 4 — Escalation (SEOC-DUTY -> NDMA-APEX -> approve)
        inc4 = _post_incident(c, "escalate")
        _wait_pending(c, inc4)
        esc = c.post(
            f"{S2}/api/v1/review/{inc4}/escalate",
            headers=_hdr("SEOC-DUTY"),
            json={"target_role": "NDMA-APEX", "reason": "Needs national coordination"},
        )
        assert esc.status_code == 200 and esc.json()["escalation_target"] == "NDMA-APEX"
        app4 = c.post(
            f"{S2}/api/v1/review/{inc4}/approve",
            headers=_hdr("NDMA-APEX"),
            json={"notes": "National sign-off"},
        )
        assert app4.status_code == 200 and app4.json()["approved_by_role"] == "NDMA-APEX"
        print("PASS Phase 4 — Escalation + higher-tier approve")

        # Phase 5 — Strict RBAC
        inc5 = _post_incident(c, "rbac")
        _wait_pending(c, inc5)
        assert c.post(f"{S2}/api/v1/review/{inc5}/approve", headers=_hdr("POL-112")).status_code == 403
        assert c.post(f"{S2}/api/v1/review/{inc5}/approve", headers=_hdr("SEOC-DUTY")).status_code == 403
        assert c.post(f"{S2}/api/v1/review/{inc5}/approve", headers=_hdr("SEOC-MISSN")).status_code == 200
        print("PASS Phase 5 — Strict RBAC enforcement")

        # Phase 6 — Health/metrics sanity
        health = c.get(f"{S2}/health").json()
        print("PASS Phase 6 — S2 health:", health["status"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
