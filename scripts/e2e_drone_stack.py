"""End-to-end smoke test for S4/S5 Drone Stack against live Docker Compose stack.

Usage:
    python scripts/e2e_drone_stack.py
"""

import os
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime

import httpx

S1_URL = os.getenv("S1_URL", "http://localhost:18001").rstrip("/")
S3_URL = os.getenv("S3_URL", "http://localhost:18003").rstrip("/")
S45_URL = os.getenv("S45_URL", "http://localhost:18004").rstrip("/")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S3_API_KEY = os.getenv("S3_API_KEY", "dev-key-change-me")
S45_API_KEY = os.getenv("S45_API_KEY", "dev-key-change-me")


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        print(f"FAIL: {msg}", file=sys.stderr)
        sys.exit(1)


def _wait_for_mission(client: httpx.Client, incident_id: str, timeout_s: float = 45.0) -> str:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = client.get(f"{S3_URL}/api/v1/missions", params={"incident_id": incident_id})
        if r.status_code == 200 and (r.json().get("items") or []):
            return str(r.json()["items"][0]["id"])
        time.sleep(2.0)
    raise RuntimeError(f"Mission for incident {incident_id} did not appear within {timeout_s}s")


def _post_incident(client: httpx.Client, label: str) -> str:
    resp = client.post(
        f"{S1_URL}/api/v1/incidents",
        headers={"X-API-Key": S1_API_KEY},
        json={
            "source": "112",
            "source_event_id": f"e2e-s45-{label}-{uuid.uuid4()}",
            "incident_type": "flood",
            "severity": "low",
            "title": f"S4/S5 E2E {label}",
            "description": "Synthetic flood for S4/S5 drone stack E2E test",
            "latitude": 28.6139,
            "longitude": 77.2090,
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    _assert(resp.status_code == 201, f"S1 POST failed: {resp.status_code} {resp.text}")
    return str(resp.json()["id"])


def main() -> None:
    # Phase 1: Register 2 drones via simulator
    subprocess.run(
        [sys.executable, "scripts/simulate_drones.py", "register", "--base", "base-delhi-01", "--count", "2"],
        check=True,
    )
    with httpx.Client(timeout=10.0) as client:
        drones = client.get(f"{S45_URL}/api/v1/drones").json()
        _assert(drones["total"] >= 2, f"Expected >=2 drones, got {drones['total']}")
        print(f"[Phase 1] Registered drones: {drones['total']}")

        # Phase 2: Full mission lifecycle with auto-complete
        inc1 = _post_incident(client, "m1")
        m1 = _wait_for_mission(client, inc1)
        ip = client.post(f"{S3_URL}/api/v1/missions/{m1}/in-progress", headers={"X-API-Key": S3_API_KEY})
        _assert(ip.status_code == 200, f"S3 /in-progress failed: {ip.status_code}")

        deadline = time.time() + 30.0
        order1 = None
        while time.time() < deadline:
            r = client.get(f"{S45_URL}/api/v1/command/orders", params={"mission_id": m1}).json()
            if r.get("items"):
                order1 = r["items"][0]
                break
            time.sleep(1.5)
        _assert(order1 is not None, "Dispatch order for mission 1 not created")
        print(f"[Phase 2] Dispatch order created: {order1['id']} drones={order1['drone_ids']}")

        subprocess.run(
            [sys.executable, "scripts/simulate_drones.py", "fly", "--mission-id", m1, "--speed-multiplier", "10"],
            check=True,
        )
        time.sleep(3.0)
        prog1 = client.get(f"{S45_URL}/api/v1/command/progress/{m1}").json()
        _assert(prog1["drones_arrived"] == prog1["drones_expected"], f"Not all arrived: {prog1}")
        m1_state = client.get(f"{S3_URL}/api/v1/missions/{m1}").json()
        _assert(m1_state["status"] == "completed", f"Expected S3 completed, got {m1_state['status']}")
        o1_after = client.get(f"{S45_URL}/api/v1/command/orders/{order1['id']}").json()
        _assert(o1_after["status"] == "completed", f"Expected order completed, got {o1_after['status']}")
        print("[Phase 2] Auto-complete loop verified end-to-end")

        # Phase 3: Recall flow
        inc2 = _post_incident(client, "m2")
        m2 = _wait_for_mission(client, inc2)
        client.post(f"{S3_URL}/api/v1/missions/{m2}/in-progress", headers={"X-API-Key": S3_API_KEY}).raise_for_status()
        deadline = time.time() + 30.0
        order2 = None
        while time.time() < deadline:
            r = client.get(f"{S45_URL}/api/v1/command/orders", params={"mission_id": m2}).json()
            if r.get("items"):
                order2 = r["items"][0]
                break
            time.sleep(1.5)
        _assert(order2 is not None, "Dispatch order for mission 2 not created")
        rec = client.post(
            f"{S45_URL}/api/v1/command/recall",
            headers={"X-API-Key": S45_API_KEY},
            json={"mission_id": m2, "reason": "operator_test"},
        )
        _assert(rec.status_code == 200 and rec.json()["recalled"] is True, f"Recall failed: {rec.text}")
        o2_after = client.get(f"{S45_URL}/api/v1/command/orders/{order2['id']}").json()
        _assert(o2_after["status"] == "recalled", f"Expected recalled, got {o2_after['status']}")
        print("[Phase 3] Recall flow verified (S3 mission remains under operator control)")

        # Phase 4: Telemetry query
        t_m1 = client.get(f"{S45_URL}/api/v1/telemetry", params={"mission_id": m1}).json()
        _assert(t_m1["total"] > 0, "Expected telemetry rows for mission 1")
        print(f"[Phase 4] Telemetry query returned {t_m1['total']} rows for mission 1")

        # Phase 5: Metrics
        metrics = client.get(f"{S45_URL}/metrics")
        _assert(metrics.status_code == 200, "/metrics failed")
        for metric_name in (
            "s45_telemetry_received_total",
            "s45_dispatch_orders_created_total",
            "s45_drones_arrived_total",
            "s45_missions_auto_completed_total",
        ):
            _assert(metric_name in metrics.text, f"Missing metric {metric_name}")
        print("[Phase 5] Metrics verified")

        # Phase 6: Health
        h = client.get(f"{S45_URL}/health").json()
        _assert(h["status"] == "ok", f"Expected health ok, got {h}")
        print(f"[Phase 6] Health verified: {h}")

    print("PASS: S4/S5 Drone Stack E2E smoke test succeeded")


if __name__ == "__main__":
    main()
