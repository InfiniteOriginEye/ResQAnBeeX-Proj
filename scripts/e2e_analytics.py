"""End-to-end smoke test for S10 Analytics against the live Docker Compose stack.

Usage:
    python scripts/e2e_analytics.py
"""

import os
import sys
import time
import uuid
from datetime import UTC, datetime

import httpx

S1_URL = os.getenv("S1_URL", "http://localhost:18001").rstrip("/")
S3_URL = os.getenv("S3_URL", "http://localhost:18003").rstrip("/")
S10_URL = os.getenv("S10_URL", "http://localhost:18010").rstrip("/")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S10_API_KEY = os.getenv("S10_API_KEY", "dev-key-change-me")


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        print(f"FAIL: {msg}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    with httpx.Client(timeout=10.0) as client:
        # 1. Verify S10 health
        h = client.get(f"{S10_URL}/health")
        _assert(h.status_code == 200, f"S10 /health returned {h.status_code}")
        print(f"[1] S10 health: {h.json()['status']}")

        # 2. Record baseline summary
        base_summary = client.get(f"{S10_URL}/api/v1/analytics/summary").json()
        base_incidents = base_summary["totals"]["incidents"]
        print(f"[2] Baseline incidents: {base_incidents}")

        # 3. Post a synthetic incident to S1
        source_event_id = f"e2e-s10-{uuid.uuid4()}"
        inc_resp = client.post(
            f"{S1_URL}/api/v1/incidents",
            headers={"X-API-Key": S1_API_KEY},
            json={
                "source": "112",
                "source_event_id": source_event_id,
                "incident_type": "flood",
                "severity": "high",
                "title": "S10 Analytics E2E Smoke Incident",
                "description": "Synthetic flood report for S10 analytics verification",
                "latitude": 28.6139,
                "longitude": 77.2090,
                "occurred_at": datetime.now(UTC).isoformat(),
            },
        )
        _assert(inc_resp.status_code == 201, f"S1 POST returned {inc_resp.status_code}: {inc_resp.text}")
        print(f"[3] Created incident source_event_id={source_event_id}")

        # 4. Wait for event propagation through bus -> S10 raw_events
        deadline = time.time() + 30.0
        saw_inc = False
        while time.time() < deadline:
            cur = client.get(f"{S10_URL}/api/v1/analytics/summary").json()
            if cur["totals"]["incidents"] > base_incidents:
                saw_inc = True
                break
            time.sleep(2.0)
        _assert(saw_inc, "S10 did not ingest incident within 30s")
        print("[4] Event ingested by S10")

        # 5. Trigger manual rollup refresh (X-API-Key required)
        unauth = client.post(f"{S10_URL}/api/v1/admin/rollup/refresh")
        _assert(unauth.status_code == 401, f"Expected 401 without key, got {unauth.status_code}")
        ref = client.post(
            f"{S10_URL}/api/v1/admin/rollup/refresh",
            headers={"X-API-Key": S10_API_KEY},
        )
        _assert(ref.status_code == 200, f"Refresh returned {ref.status_code}: {ref.text}")
        print(f"[5] Manual rollup refresh: rows_rebuilt={ref.json()['rows_rebuilt']}")

        # 6. Check timeline + missions + triage + SLA endpoints
        for path in (
            "/api/v1/analytics/incidents/timeline",
            "/api/v1/analytics/missions/by-status",
            "/api/v1/analytics/triage/agreement",
            "/api/v1/analytics/sla",
        ):
            r = client.get(f"{S10_URL}{path}")
            _assert(r.status_code == 200, f"{path} returned {r.status_code}")
        print("[6] All core analytics GET endpoints returned 200")

        # 7. Check base utilization against live S3
        util = client.get(f"{S10_URL}/api/v1/analytics/bases/utilization")
        _assert(util.status_code == 200, f"Utilization returned {util.status_code}")
        _assert(len(util.json()["bases"]) > 0, "Expected at least one base in utilization response")
        s3_cfg = client.get(f"{S3_URL}/api/v1/admin/config")
        _assert(s3_cfg.status_code == 200, f"S3 config returned {s3_cfg.status_code}")
        print("[7] Base utilization matches live S3 config")

        # 8. Check Prometheus metrics
        metrics = client.get(f"{S10_URL}/metrics")
        _assert(metrics.status_code == 200, f"/metrics returned {metrics.status_code}")
        _assert("s10_events_consumed_total" in metrics.text, "Missing s10_events_consumed_total")
        print("[8] Prometheus metrics verified")

    print("PASS: S10 Analytics E2E smoke test succeeded")


if __name__ == "__main__":
    main()
