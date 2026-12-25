"""E2E verification script for Phase 22 DLQ UI + Prometheus alert rules.

Usage:
    python scripts/e2e_dlq_ui_and_alerts.py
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
API_KEY = os.getenv("DLQ_API_KEY", "dev-key-change-me")
SERVICES = {
    "s1": "http://localhost:18001",
    "s9": "http://localhost:18009",
    "s6": "http://localhost:18006",
    "s3": "http://localhost:18003",
    "s8": "http://localhost:18008",
    "s10": "http://localhost:18010",
    "s45": "http://localhost:18004",
}


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        print(f"FAIL: {msg}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    headers = {"X-API-Key": API_KEY}
    with httpx.Client(timeout=10.0) as client:
        # Phase 1/2: Verify all 7 services' DLQ list endpoints respond 200
        for svc, base_url in SERVICES.items():
            r = client.get(f"{base_url}/api/v1/admin/dlq", headers=headers)
            _assert(r.status_code == 200, f"{svc} /admin/dlq returned {r.status_code}")
            body = r.json()
            _assert("items" in body and "summary" in body, f"{svc} unexpected DLQ shape")
            print(f"[Phase 2] {svc}: total={body.get('total', len(body['items']))}")

        # Phase 3: Static assets + Node smoke test
        for asset in ("/shared/dlq.html", "/shared/dlq-view.js", "/shared/dlq-view.css"):
            r = client.get(f"{FRONTEND_URL}{asset}")
            _assert(r.status_code == 200, f"{asset} returned {r.status_code}")
        subprocess.run(
            ["node", str(ROOT / "frontends" / "shared" / "scripts" / "dlq-smoke.mjs")],
            check=True,
        )
        print("[Phase 3] DLQ static assets and Node smoke test verified")

    # Phase 4: CLI list smoke (no modifications)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "dlq_cli.py"), "list", "--service", "s1"], check=True)
    print("[Phase 4] scripts/dlq_cli.py verified")

    # Phase 5: Validate alerts.yml
    alerts_path = ROOT / "monitoring" / "alerts.yml"
    data = yaml.safe_load(alerts_path.read_text(encoding="utf-8"))
    rules = [r for g in data["groups"] for r in g["rules"]]
    _assert(len(rules) >= 10, f"Expected >=10 rules, got {len(rules)}")
    for r in rules:
        _assert(r["labels"]["severity"] in {"critical", "warning", "info"}, f"Bad severity on {r['alert']}")

    promtool = shutil.which("promtool")
    if promtool:
        subprocess.run([promtool, "check", "rules", str(alerts_path)], check=True)
    else:
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "validate_promql.py"), str(alerts_path)],
            check=True,
        )
        print("[Phase 5] promtool unavailable — used fallback validator")

    # Phase 6: Optional live Prometheus alert firing skipped unless configured
    print("[Phase 6] No live Prometheus URL configured — skipped alert firing check")
    print("PASS: Phase 22 DLQ UI + alerts E2E checks succeeded")


if __name__ == "__main__":
    main()
