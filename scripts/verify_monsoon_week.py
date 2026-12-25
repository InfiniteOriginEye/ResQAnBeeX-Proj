"""Verification script for the Monsoon Week 2024 demo scenario.

Usage:
    python scripts/verify_monsoon_week.py
"""

import os
import sys
from datetime import UTC, datetime, timedelta

import httpx

S1 = os.getenv("S1_URL", "http://127.0.0.1:18001").rstrip("/")
S9 = os.getenv("S9_URL", "http://127.0.0.1:18009").rstrip("/")
S6 = os.getenv("S6_URL", "http://127.0.0.1:18006").rstrip("/")
S3 = os.getenv("S3_URL", "http://127.0.0.1:18003").rstrip("/")
S10 = os.getenv("S10_URL", "http://127.0.0.1:18010").rstrip("/")
S45 = os.getenv("S45_URL", "http://127.0.0.1:18004").rstrip("/")
API_KEY = os.getenv("RESQ_API_KEY", "dev-key-change-me")


def main() -> int:
    passed = 0
    failed = 0

    def check(label: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"  PASS  {label}" + (f" ({detail})" if detail else ""))
        else:
            failed += 1
            print(f"  FAIL  {label}" + (f" ({detail})" if detail else ""))

    hdrs = {"X-API-Key": API_KEY}
    with httpx.Client(timeout=10.0) as c:
        # S1
        inc = c.get(f"{S1}/api/v1/incidents", params={"limit": 100}).json()
        inc_items = inc.get("items", [])
        check("S1 incidents >= 20", inc.get("total", len(inc_items)) >= 20, f"total={inc.get('total')}")
        inc01 = next((i for i in inc_items if i.get("source_event_id") == "MW24-SRC-01"), None)
        check("S1 MW24-SRC-01 present", inc01 is not None)

        # S9
        tri = c.get(f"{S9}/api/v1/triage", params={"limit": 100}).json()
        check("S9 triage total == 20", tri.get("total") == 20, f"total={tri.get('total')}")
        if inc01:
            t01 = c.get(f"{S9}/api/v1/triage/{inc01['id']}").json()
            check("S9 INC-01 hybrid + conf~0.87", t01.get("triage_method") == "hybrid" and abs(float(t01.get("ml_confidence") or 0) - 0.87) < 0.02, str(t01.get("ml_confidence")))

        # S6
        disp = c.get(f"{S6}/api/v1/dispatch", params={"limit": 100}).json()
        d_items = disp.get("items", [])
        blocked = sum(1 for d in d_items if d.get("decision") == "blocked")
        ready = sum(1 for d in d_items if d.get("decision") == "ready")
        check("S6 dispatch total == 20", disp.get("total") == 20, f"ready={ready}, blocked={blocked}")
        check("S6 blocked == 7 & ready == 13", blocked == 7 and ready == 13)
        drift = c.get(f"{S6}/api/v1/admin/config-drift").json()
        check("S6 config drift clean", drift.get("drifted") is False, f"drifted={drift.get('drifted')}")

        # S3
        mis = c.get(f"{S3}/api/v1/missions", params={"limit": 100}).json()
        m_items = mis.get("items", [])
        check("S3 missions total == 17", mis.get("total") == 17, f"total={mis.get('total')}")
        check("S3 completed == 13", sum(1 for m in m_items if m["status"] == "completed") == 13)
        check("S3 in_progress == 2", sum(1 for m in m_items if m["status"] == "in_progress") == 2)
        check("S3 assigned == 2", sum(1 for m in m_items if m["status"] == "assigned") == 2)
        if inc01:
            inc01_m = next(
                (
                    m
                    for m in m_items
                    if m["incident_id"] == inc01["id"]
                    and len(m.get("assignments") or []) == 2
                    and (m["assignments"][0].get("unit_subtype") == "heavy_lift")
                ),
                None,
            )
            if inc01_m:
                ev = c.get(f"{S3}/api/v1/missions/{inc01_m['id']}/events").json()
                check("S3 INC-01 mission has 5 events", ev.get("total") == 5, f"total={ev.get('total')}")
            else:
                check("S3 INC-01 heavy_lift mission found", False, "not found")

        # S10
        ref = c.post(f"{S10}/api/v1/admin/rollup/refresh", headers=hdrs).json()
        check("S10 rollup refresh ok", ref.get("refreshed") is True, f"rows={ref.get('rows_rebuilt')}")
        summary = c.get(f"{S10}/api/v1/analytics/summary").json()
        check("S10 summary incidents == 20", summary["totals"]["incidents"] == 20, str(summary["totals"]))
        since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
        tl = c.get(f"{S10}/api/v1/analytics/incidents/timeline", params={"since": since}).json()
        check("S10 timeline non-empty", tl["total"] > 0, f"buckets={tl['total']}")
        ta = c.get(f"{S10}/api/v1/analytics/triage/agreement", params={"since": since}).json()
        check("S10 triage agreement 0.1..0.9", 0.1 <= ta["agreement_rate"] <= 0.9, f"rate={ta['agreement_rate']}")
        sla = c.get(f"{S10}/api/v1/analytics/sla").json()
        check("S10 SLA metrics populated", len(sla.get("metrics", [])) >= 3, f"count={len(sla.get('metrics', []))}")
        util = c.get(f"{S10}/api/v1/analytics/bases/utilization").json()
        check("S10 utilization returns 7 bases", len(util.get("bases", [])) == 7)
        by_b = {b["base_id"]: b for b in util.get("bases", [])}
        check("S10 Delhi missions_7d > 0 & Chennai == 0", by_b["base-delhi-01"]["missions_7d"] > 0 and by_b["base-chennai-01"]["missions_7d"] == 0)

        # S4S5
        orders = c.get(f"{S45}/api/v1/command/orders").json()
        check("S4S5 dispatch_orders total == 15", orders.get("total") == 15, f"total={orders.get('total')}")

        # DLQ
        for svc, url in [("S1", S1), ("S9", S9), ("S6", S6)]:
            dlq = c.get(f"{url}/api/v1/admin/dlq", headers=hdrs).json()
            check(f"{svc} DLQ total == 1", dlq.get("total") == 1, f"total={dlq.get('total')}")

    print(f"\nSUMMARY: passed={passed} failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
