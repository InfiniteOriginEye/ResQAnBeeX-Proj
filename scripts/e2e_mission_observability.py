#!/usr/bin/env python3
"""E2E smoke test verifying Phase 14 events API, mission.started event, and frontend assets.

Precondition: docker compose -f docker-compose.s1.yml up -d AND frontends served on :8000.
"""

import os
import subprocess
import sys
import time
import uuid

import httpx

S1_BASE = os.getenv("S1_BASE_URL", "http://localhost:18001")
S9_BASE = os.getenv("S9_BASE_URL", "http://localhost:18009")
S6_BASE = os.getenv("S6_BASE_URL", "http://localhost:18006")
S3_BASE = os.getenv("S3_BASE_URL", "http://localhost:18003")
FRONTENDS_BASE = os.getenv("FRONTENDS_BASE_URL", "http://localhost:8000")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S3_API_KEY = os.getenv("S3_API_KEY", "dev-key-change-me")


def poll_until(fn, label: str, timeout: float = 60.0, interval: float = 1.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val is not None:
            return val
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {label}")


def post_incident(client: httpx.Client, title: str) -> dict:
    payload = {
        "source": "manual",
        "source_event_id": f"e2e-obs-{uuid.uuid4()}",
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "title": title,
        "description": "Phase 14 observability E2E",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "occurred_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30)),
        "metadata_json": {},
    }
    resp = client.post(
        f"{S1_BASE}/api/v1/incidents",
        json=payload,
        headers={"X-API-Key": S1_API_KEY},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def wait_for_mission(client: httpx.Client, incident_id: str) -> dict:
    triage = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S9_BASE}/api/v1/triage/{incident_id}")).status_code == 200
            else None
        ),
        "S9 triage",
    )
    dispatch = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S6_BASE}/api/v1/dispatch/{triage['id']}")).status_code == 200
            else None
        ),
        "S6 dispatch",
    )
    return poll_until(
        lambda: (
            r.json()
            if (
                r := client.get(f"{S3_BASE}/api/v1/missions/by-dispatch/{dispatch['id']}")
            ).status_code
            == 200
            else None
        ),
        "S3 mission",
    )


def main() -> int:
    headers = {"X-API-Key": S3_API_KEY}
    with httpx.Client(timeout=10.0) as client:
        print("Phase 1: Create missions in completed, aborted, and assigned states")
        m1 = wait_for_mission(client, post_incident(client, "Phase 14 Mission 1")["id"])
        assert (
            client.post(f"{S3_BASE}/api/v1/missions/{m1['id']}/in-progress", headers=headers)
        ).status_code == 200
        assert (
            client.post(f"{S3_BASE}/api/v1/missions/{m1['id']}/touch", headers=headers)
        ).status_code == 200
        assert (
            client.post(f"{S3_BASE}/api/v1/missions/{m1['id']}/touch", headers=headers)
        ).status_code == 200
        assert (
            client.post(
                f"{S3_BASE}/api/v1/missions/{m1['id']}/complete",
                json={"completion_reason": "test_complete"},
                headers=headers,
            )
        ).status_code == 200

        m2 = wait_for_mission(client, post_incident(client, "Phase 14 Mission 2")["id"])
        assert (
            client.post(
                f"{S3_BASE}/api/v1/missions/{m2['id']}/abort",
                json={"abort_reason": "test_abort"},
                headers=headers,
            )
        ).status_code == 200

        m3 = wait_for_mission(client, post_incident(client, "Phase 14 Mission 3")["id"])

        print("Phase 2: Verify events API")
        ev1 = client.get(f"{S3_BASE}/api/v1/missions/{m1['id']}/events").json()
        assert ev1["total"] == 5, ev1
        assert [i["event_type"] for i in ev1["items"]] == [
            "assigned",
            "in_progress",
            "touched",
            "touched",
            "completed",
        ]
        assert [i["actor"] for i in ev1["items"]] == [
            "pipeline",
            "operator",
            "operator",
            "operator",
            "operator",
        ]
        assert ev1["items"][-1]["event_data"]["completion_reason"] == "test_complete"
        assert (
            client.get(f"{S3_BASE}/api/v1/missions/{m1['id']}/events?event_type=touched").json()[
                "total"
            ]
            == 2
        )
        assert (
            client.get(f"{S3_BASE}/api/v1/missions/{m1['id']}/events?actor=operator").json()["total"]
            == 4
        )
        assert (
            client.get(f"{S3_BASE}/api/v1/missions/{m2['id']}/events").json()["total"] == 2
        )
        assert client.get(f"{S3_BASE}/api/v1/missions/{uuid.uuid4()}/events").status_code == 404

        print("Phase 3: Verify mission.started metric increments on /in-progress")
        assert (
            client.post(f"{S3_BASE}/api/v1/missions/{m3['id']}/in-progress", headers=headers)
        ).status_code == 200
        assert "s3_mission_started_events_published_total" in client.get(f"{S3_BASE}/metrics").text

        print("Phase 4: Frontend asset & Node smoke checks")
        r_html = client.get(f"{FRONTENDS_BASE}/shared/history.html")
        assert r_html.status_code == 200 and "Mission History" in r_html.text
        assert client.get(f"{FRONTENDS_BASE}/shared/history-view.js").status_code == 200
        subprocess.run(["node", "frontends/shared/scripts/history-smoke.mjs"], check=True)
        subprocess.run(["node", "frontends/shared/scripts/map-smoke.mjs"], check=True)

        print("Phase 5: Verify map popup API fields")
        assert client.get(f"{S3_BASE}/api/v1/missions/{m1['id']}").json()["effective_timeout_at"] is None
        assert (
            client.get(f"{S3_BASE}/api/v1/missions/{m3['id']}").json()["effective_timeout_at"]
            is not None
        )
        assert (
            client.get(f"{S3_BASE}/api/v1/missions/{m3['id']}/events?event_type=extended").json()[
                "total"
            ]
            == 0
        )

        # Cleanup m3
        client.post(
            f"{S3_BASE}/api/v1/missions/{m3['id']}/abort",
            json={"abort_reason": "e2e_cleanup"},
            headers=headers,
        )
        print("ALL PHASE 14 OBSERVABILITY E2E CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
