"""E2E verification script for Phase 24 Multi-Region Expansion + Repo Audit.

Usage:
    python scripts/e2e_multiregion_and_audit.py
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
S3_URL = os.getenv("S3_URL", "http://localhost:18003").rstrip("/")
S6_URL = os.getenv("S6_URL", "http://localhost:18006").rstrip("/")
S6_API_KEY = os.getenv("S6_API_KEY", "dev-key-change-me")


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        print(f"FAIL: {msg}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    with httpx.Client(timeout=10.0) as client:
        # Phase 1: Config endpoints + zero drift across 7 cities
        cfg = client.get(f"{S3_URL}/api/v1/admin/config")
        _assert(cfg.status_code == 200, f"S3 config returned {cfg.status_code}")
        s3_bases = cfg.json()["bases"]
        _assert(len(s3_bases) == 7, f"Expected 7 S3 bases, got {len(s3_bases)}")

        bases = client.get(f"{S6_URL}/api/v1/bases")
        _assert(bases.status_code == 200 and bases.json()["total"] == 7, "Expected 7 S6 bases")

        hazards = client.get(f"{S6_URL}/api/v1/hazards", params={"active_only": "false"})
        _assert(hazards.status_code == 200 and hazards.json()["total"] >= 8, "Expected >=8 hazards")

        drift = client.get(f"{S6_URL}/api/v1/admin/config-drift")
        _assert(drift.status_code == 200, f"S6 config-drift returned {drift.status_code}")
        _assert(drift.json()["drifted"] is False, f"Unexpected drift: {drift.json()}")
        print("[Phase 1] 7 bases verified in S3 and S6 with zero config drift")

        # Phase 4: Spot-check fleet variance
        by_id = {b["base_id"]: b for b in s3_bases}
        _assert(by_id["base-pune-01"]["fleet"]["drone"]["quadcopter"] == 6, "Pune quad != 6")
        _assert(by_id["base-bengaluru-01"]["fleet"]["drone"]["quadcopter"] == 10, "Bengaluru quad != 10")
        _assert(by_id["base-delhi-01"]["fleet"]["drone"]["quadcopter"] == 10, "Delhi quad != 10")
        print("[Phase 4] Fleet tier variance confirmed")

    # Phase 5-7: Audit report generation + timing
    t0 = time.perf_counter()
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "audit_repo.py"), "--output", "docs/AUDIT.md"],
        check=True,
    )
    elapsed = time.perf_counter() - t0
    _assert(res.returncode == 0 and elapsed < 30.0, f"Audit failed or slow: {elapsed:.2f}s")
    audit_text = (ROOT / "docs" / "AUDIT.md").read_text(encoding="utf-8")
    for heading in (
        "## Executive Summary",
        "## Critical Findings",
        "## High Findings",
        "## Medium Findings",
        "## Low Findings",
        "## Section: Empty Files",
        "## Section: TODO Markers",
        "## Section: Missing Files Per Service",
        "## Section: Secrets Scan",
        "## Recommendations for Phase 25",
    ):
        _assert(heading in audit_text, f"Missing heading in AUDIT.md: {heading}")
    print(f"[Phase 5-7] Audit generated and verified in {elapsed:.2f}s")
    print("PASS: Phase 24 E2E checks succeeded")


if __name__ == "__main__":
    main()
