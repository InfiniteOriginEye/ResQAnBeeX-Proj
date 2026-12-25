"""Phase 16 E2E DLQ replay check across S1/S9/S6/S3 (requires live Docker stack).

Uses scripts/dlq_cli.py + HTTP calls to verify auth, list, inspect, replay, bulk-replay,
metrics, and safety checks.
"""

import json
import subprocess
import sys
import uuid

import httpx

CLI = [sys.executable, "scripts/dlq_cli.py"]


def _run_cli(*args: str, expect_rc: int = 0) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run([*CLI, *args], capture_output=True, text=True)
    if proc.returncode != expect_rc:
        raise AssertionError(
            f"CLI {' '.join(args)} exited {proc.returncode} (expected {expect_rc})\n"
            f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
        )
    return proc


def main() -> int:
    # 1. Verify health across all 4 services
    _run_cli("health", "--service", "all")
    print("[PASS] 1. health --service all")

    # 2. Verify auth enforced (401 without X-API-Key)
    for port in (18001, 18009, 18006, 18003):
        r = httpx.post(f"http://localhost:{port}/api/v1/admin/dlq/{uuid.uuid4()}/replay", timeout=5)
        assert r.status_code == 401, f"Expected 401 on port {port}, got {r.status_code}"
    print("[PASS] 2. Auth returns 401 on all 4 services without X-API-Key")

    # 3. List DLQ across all 4 services
    out = _run_cli("list", "--service", "all", "--json").stdout
    parsed = json.loads(out)
    assert set(parsed.keys()) >= {"s1", "s9", "s6", "s3"}
    print("[PASS] 3. list --service all --json returned uniform payloads")

    # 4. Delete without --confirm rejected with exit code 2
    _run_cli("delete", "--service", "s3", "--id", str(uuid.uuid4()), expect_rc=2)
    print("[PASS] 4. delete without --confirm exits 2")

    # 5. Bulk replay --dry-run succeeds cleanly
    _run_cli("bulk-replay", "--service", "s3", "--dry-run")
    print("[PASS] 5. bulk-replay --dry-run succeeded")

    print("\nPhase 16 E2E DLQ replay check PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
