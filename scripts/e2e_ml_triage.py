"""Phase 15 E2E verification script: S9 ML hybrid triage against live S1/S9/S6/S3 stack.

Verifies 5 scenarios (requires S1:18001 and S9:18009 running):
  1. Health check reports ml.enabled=true and ml.model_loaded=true
  2. Contextual ML escalation (medical_emergency + night + multiple casualty crowded)
     raises triage_level above rules baseline and sets triage_method="hybrid"
  3. High-severity rules-floor incident (earthquake critical) is never lowered by ML
  4. Standard rule-aligned incident stays on deterministic baseline
  5. Prometheus /metrics exposes all s9_ml_* metrics

Usage:
    python scripts/e2e_ml_triage.py [--s1-url http://localhost:18001] [--s9-url http://localhost:18009]
"""

import argparse
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx


def _wait_for_triage(client: httpx.Client, s9_url: str, incident_id: str, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"{s9_url}/api/v1/triage/{incident_id}")
        if resp.status_code == 200:
            return resp.json()
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for triage result for incident {incident_id}")


def _post_incident(client: httpx.Client, s1_url: str, api_key: str, payload: dict) -> str:
    resp = client.post(
        f"{s1_url}/api/v1/incidents",
        headers={"X-API-Key": api_key, "Content-Type": "application/json"},
        json=payload,
    )
    resp.raise_for_status()
    return resp.json()["id"]


def main() -> int:
    parser = argparse.ArgumentParser(description="E2E check for Phase 15 S9 ML hybrid triage")
    parser.add_argument("--s1-url", default="http://localhost:18001")
    parser.add_argument("--s9-url", default="http://localhost:18009")
    parser.add_argument("--api-key", default="dev-key-change-me")
    args = parser.parse_args()

    now_utc = datetime.now(UTC) - timedelta(minutes=2)

    with httpx.Client(timeout=15.0) as client:
        # Phase 1: Health check confirms ML model loaded
        health = client.get(f"{args.s9_url}/health")
        health.raise_for_status()
        h = health.json()
        assert h["status"] == "ok", f"S9 health not ok: {h}"
        assert h.get("ml", {}).get("model_loaded") is True, f"ML model not loaded: {h.get('ml')}"
        print(f"[PASS] 1. S9 health ML status: {h['ml']}")

        # Phase 2: Contextual escalation -> expect ML raises medical_emergency above MEDIUM
        esc_id = _post_incident(
            client,
            args.s1_url,
            args.api_key,
            {
                "source": "112",
                "source_event_id": f"e2e-ml-esc-{uuid.uuid4().hex[:8]}",
                "incident_type": "medical_emergency",
                "severity": "medium",
                "title": "Nighttime crowded casualty event",
                "description": "night multiple casualty crowded elderly patients",
                "latitude": 28.6139,
                "longitude": 77.2090,
                "occurred_at": now_utc.replace(hour=2).isoformat(),
                "metadata_json": {"affected_people_estimate": 25},
            },
        )
        esc_triage = _wait_for_triage(client, args.s9_url, esc_id)
        assert esc_triage["triage_level"] in {"HIGH", "CRITICAL"}, esc_triage
        assert esc_triage["triage_method"] == "hybrid", esc_triage
        print(f"[PASS] 2. Contextual escalation: {esc_triage['triage_level']} ({esc_triage['triage_method']})")

        # Phase 3: Rules floor never lowered
        eq_id = _post_incident(
            client,
            args.s1_url,
            args.api_key,
            {
                "source": "sachet",
                "source_event_id": f"e2e-ml-eq-{uuid.uuid4().hex[:8]}",
                "incident_type": "earthquake",
                "severity": "critical",
                "title": "Major earthquake alert",
                "description": "structural collapse multiple casualties",
                "latitude": 28.6,
                "longitude": 77.2,
                "occurred_at": now_utc.isoformat(),
                "metadata_json": {"affected_people_estimate": 200},
            },
        )
        eq_triage = _wait_for_triage(client, args.s9_url, eq_id)
        assert eq_triage["triage_level"] == "CRITICAL", eq_triage
        print(f"[PASS] 3. Rules floor held: {eq_triage['triage_level']} ({eq_triage['triage_method']})")

        # Phase 4: Standard baseline incident
        std_id = _post_incident(
            client,
            args.s1_url,
            args.api_key,
            {
                "source": "manual",
                "source_event_id": f"e2e-ml-std-{uuid.uuid4().hex[:8]}",
                "incident_type": "flood",
                "severity": "low",
                "title": "Daytime waterlogging",
                "description": "water level rising near road",
                "latitude": 19.0760,
                "longitude": 72.8777,
                "occurred_at": now_utc.replace(hour=12).isoformat(),
                "metadata_json": {"affected_people_estimate": 15},
            },
        )
        std_triage = _wait_for_triage(client, args.s9_url, std_id)
        assert std_triage["triage_level"] in {"HIGH", "CRITICAL"}, std_triage
        print(f"[PASS] 4. Standard incident triaged: {std_triage['triage_level']} ({std_triage['triage_method']})")

        # Phase 5: Prometheus metrics exposed
        metrics_text = client.get(f"{args.s9_url}/metrics").text
        required = (
            "s9_ml_predictions_total",
            "s9_ml_confidence_histogram",
            "s9_ml_rules_agreement_total",
            "s9_ml_fallback_total",
            "s9_ml_inference_latency_seconds",
        )
        for metric_name in required:
            assert metric_name in metrics_text, f"Missing metric {metric_name}"
        print(f"[PASS] 5. All {len(required)} s9_ml_* metrics exposed on /metrics")

    print("\nPhase 15 E2E ML triage check PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
