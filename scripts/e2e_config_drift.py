"""Phase 19 E2E smoke check for S3<->S6 config drift detection (requires Docker stack)."""

import subprocess
import sys

import httpx

S3_URL = "http://localhost:18003"
S6_URL = "http://localhost:18006"
HEADERS = {"X-API-Key": "dev-key-change-me"}


def main() -> int:
    with httpx.Client(timeout=15.0) as client:
        s3_cfg = client.get(f"{S3_URL}/api/v1/admin/config")
        s3_cfg.raise_for_status()
        assert len(s3_cfg.json()["bases"]) >= 2
        print(f"[PASS] 1. S3 /admin/config returned {len(s3_cfg.json()['bases'])} bases")

        assert client.post(f"{S6_URL}/api/v1/admin/config-drift/check").status_code == 401
        chk = client.post(f"{S6_URL}/api/v1/admin/config-drift/check", headers=HEADERS)
        chk.raise_for_status()
        assert chk.json()["last_check_result"] in {"ok", "drift"}
        print(f"[PASS] 2. S6 POST /config-drift/check result={chk.json()['last_check_result']}")

        health = client.get(f"{S6_URL}/health")
        health.raise_for_status()
        assert "config_drift" in health.json()
        print(f"[PASS] 3. S6 /health config_drift={health.json()['config_drift']}")

        metrics = client.get(f"{S6_URL}/metrics")
        metrics.raise_for_status()
        for m in (
            "s6_config_drift_checks_total",
            "s6_config_drift_detected",
            "s6_config_drift_items_gauge",
            "s6_config_drift_items_by_type",
        ):
            assert m in metrics.text, f"Missing {m}"
        print("[PASS] 4. All 4 s6_config_drift_* metrics exposed")

    proc = subprocess.run(
        [sys.executable, "scripts/config_drift_cli.py", "diff", "--json"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode in {0, 1}, f"CLI failed rc={proc.returncode}: {proc.stderr}"
    print(f"[PASS] 5. config_drift_cli.py diff --json exited {proc.returncode}")
    print("\nPhase 19 E2E config drift check PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
