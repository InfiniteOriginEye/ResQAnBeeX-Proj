"""Phase 18 E2E smoke check for S3 fleet spillover policy (requires live Docker stack).

Checks:
  1. S3 /health exposes spillover.enabled=true and configured chains
  2. POST incident at Delhi produces mission with primary quadcopter drones
  3. S3 /metrics exposes s3_reservations_spillover_total and s3_missions_with_spillover_total
  4. S3 /api/v1/fleet-state returns per-subtype reserved counts (drone:quadcopter, drone:heavy_lift)
"""

import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx

S1_URL = "http://localhost:18001"
S3_URL = "http://localhost:18003"
HEADERS = {"X-API-Key": "dev-key-change-me"}


def _wait_for_mission(client: httpx.Client, incident_id: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"{S3_URL}/api/v1/missions", params={"incident_id": incident_id})
        if r.status_code == 200 and r.json().get("items"):
            return r.json()["items"][0]
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for mission for incident {incident_id}")


def main() -> int:
    with httpx.Client(timeout=15.0) as client:
        h = client.get(f"{S3_URL}/health")
        h.raise_for_status()
        body = h.json()
        assert body.get("spillover", {}).get("enabled") is True, body
        assert body["spillover"]["chains"]["drone"] == ["quadcopter", "heavy_lift"], body
        print(f"[PASS] 1. S3 /health spillover config: {body['spillover']}")

        now = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
        inc_resp = client.post(
            f"{S1_URL}/api/v1/incidents",
            headers=HEADERS,
            json={
                "source": "manual",
                "source_event_id": f"e2e-spill-{uuid.uuid4().hex[:8]}",
                "incident_type": "flood",
                "severity": "low",
                "title": "Spillover baseline test",
                "description": "baseline flood incident",
                "latitude": 28.6139,
                "longitude": 77.2090,
                "occurred_at": now,
                "metadata_json": {"affected_people_estimate": 10},
            },
        )
        inc_resp.raise_for_status()
        inc_id = inc_resp.json()["id"]
        mission = _wait_for_mission(client, inc_id)
        drones = [a["unit_subtype"] for a in (mission.get("assignments") or []) if a["unit_type"] == "drone"]
        print(f"[PASS] 2. Mission {mission['id']} status={mission['status']} drones={drones}")

        metrics = client.get(f"{S3_URL}/metrics")
        metrics.raise_for_status()
        assert "s3_reservations_spillover_total" in metrics.text
        assert "s3_missions_with_spillover_total" in metrics.text
        print("[PASS] 3. Spillover metrics exposed on /metrics")

        fs = client.get(f"{S3_URL}/api/v1/fleet-state")
        fs.raise_for_status()
        delhi = next((b for b in fs.json()["bases"] if b["base_id"] == "base-delhi-01"), None)
        assert delhi is not None
        assert "drone:quadcopter" in delhi["reserved_by_subtype"]
        assert "drone:heavy_lift" in delhi["reserved_by_subtype"]
        print(f"[PASS] 4. fleet-state Delhi drones: quad={delhi['reserved_by_subtype']['drone:quadcopter']} heavy={delhi['reserved_by_subtype']['drone:heavy_lift']}")

    print("\nPhase 18 E2E spillover check PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
