"""E2E verification script for Phase 23 Analytics UI + ML Versioning, Drift & Retraining.

Usage:
    python scripts/e2e_analytics_and_ml.py
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8000").rstrip("/")
S9_URL = os.getenv("S9_URL", "http://localhost:18009").rstrip("/")
S10_URL = os.getenv("S10_URL", "http://localhost:18010").rstrip("/")
S9_API_KEY = os.getenv("S9_API_KEY", "dev-key-change-me")
S10_API_KEY = os.getenv("S10_API_KEY", "dev-key-change-me")


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        print(f"FAIL: {msg}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    with httpx.Client(timeout=10.0) as client:
        # Phase 1: S10 rollup refresh + 6 report endpoints
        ref = client.post(
            f"{S10_URL}/api/v1/admin/rollup/refresh",
            headers={"X-API-Key": S10_API_KEY},
        )
        _assert(ref.status_code == 200, f"S10 refresh returned {ref.status_code}")
        for path in (
            "/api/v1/analytics/summary",
            "/api/v1/analytics/incidents/timeline",
            "/api/v1/analytics/missions/by-status",
            "/api/v1/analytics/triage/agreement",
            "/api/v1/analytics/sla",
            "/api/v1/analytics/bases/utilization",
        ):
            r = client.get(f"{S10_URL}{path}")
            _assert(r.status_code == 200, f"{path} returned {r.status_code}")
        print("[Phase 1] S10 6 analytics endpoints verified")

        # Phase 2: Analytics UI static assets + Node smoke test
        for asset in ("/shared/analytics.html", "/shared/analytics-view.js"):
            r = client.get(f"{FRONTEND_URL}{asset}")
            _assert(r.status_code == 200, f"{asset} returned {r.status_code}")
        subprocess.run(
            ["node", str(ROOT / "frontends" / "shared" / "scripts" / "analytics-smoke.mjs")],
            check=True,
        )
        print("[Phase 2] Analytics UI static assets and Node smoke verified")

        # Phase 3: ML versioning API & health
        ver = client.get(
            f"{S9_URL}/api/v1/admin/ml/versions",
            headers={"X-API-Key": S9_API_KEY},
        )
        _assert(ver.status_code == 200, f"S9 versions returned {ver.status_code}")
        _assert(any(v["version"] == "v1.0" for v in ver.json()["versions"]), "Missing v1.0")
        h = client.get(f"{S9_URL}/health").json()
        _assert("drift" in h["ml"] and "versions_available" in h["ml"], f"Unexpected ml health: {h}")
        print(f"[Phase 3] S9 ML health: version={h['ml']['model_version']} available={h['ml']['versions_available']}")

        # Phase 4-5: Retrain dry-run + version switch endpoint
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "ml_retrain.py"), "--version", "v1.1", "--dry-run"],
            check=True,
        )
        sw = client.post(
            f"{S9_URL}/api/v1/admin/ml/switch",
            params={"version": "v1.0"},
            headers={"X-API-Key": S9_API_KEY},
        )
        _assert(sw.status_code == 200, f"S9 switch returned {sw.status_code}")
        print("[Phase 4-5] Retrain dry-run & switch verified")

        # Phase 6: Drift metrics exposed
        metrics = client.get(f"{S9_URL}/metrics")
        _assert(metrics.status_code == 200, "/metrics failed")
        _assert("s9_ml_drift_detected" in metrics.text, "Missing s9_ml_drift_detected")
        print("[Phase 6] Drift metrics verified")

    # Phase 7: Alert rules
    alerts_path = ROOT / "monitoring" / "alerts.yml"
    data = yaml.safe_load(alerts_path.read_text(encoding="utf-8"))
    names = {r["alert"] for g in data["groups"] for r in g["rules"]}
    _assert("ResQMLDriftDetected" in names, "Missing ResQMLDriftDetected")
    _assert("ResQMLConfidenceDrop" in names, "Missing ResQMLConfidenceDrop")
    promtool = shutil.which("promtool")
    if promtool:
        subprocess.run([promtool, "check", "rules", str(alerts_path)], check=True)
    else:
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "validate_promql.py"), str(alerts_path)],
            check=True,
        )
    print("[Phase 7] Alert rules verified")

    # Phase 8: Rollback pointer verification
    subprocess.run([sys.executable, str(ROOT / "scripts" / "ml_promote.py"), "--version", "v1.0"], check=True)
    print("[Phase 8] Rollback script verified")
    print("PASS: Phase 23 E2E checks succeeded")


if __name__ == "__main__":
    main()
