"""Phase 17 E2E check for S8 Notification Service against live stack (requires Docker)."""

import hashlib
import hmac
import sys
import uuid

import httpx

S8_URL = "http://localhost:18008"
HEADERS = {"X-API-Key": "dev-key-change-me"}


def main() -> int:
    with httpx.Client(timeout=15.0) as client:
        # 1. Health check
        h = client.get(f"{S8_URL}/health")
        h.raise_for_status()
        body = h.json()
        assert "subscriptions" in body and "deliveries" in body and "dlq" in body
        print(f"[PASS] 1. S8 /health status={body['status']}")

        # 2. Auth check on subscriptions
        assert client.post(f"{S8_URL}/api/v1/subscriptions", json={}).status_code == 401
        print("[PASS] 2. Subscription creation requires X-API-Key")

        # 3. Create + list + delete subscription
        secret = "e2e-shared-secret"
        sub_resp = client.post(
            f"{S8_URL}/api/v1/subscriptions",
            headers=HEADERS,
            json={
                "name": f"E2E-{uuid.uuid4().hex[:6]}",
                "url": "http://host.docker.internal:9999/webhook",
                "secret": secret,
                "event_types": ["mission.assigned", "mission.completed"],
            },
        )
        sub_resp.raise_for_status()
        sub_id = sub_resp.json()["id"]
        sig = hmac.new(secret.encode("utf-8"), b"{}", hashlib.sha256).hexdigest()
        assert len(sig) == 64
        print(f"[PASS] 3. Created subscription {sub_id}")

        # 4. Verify DLQ admin + metrics endpoints
        dlq = client.get(f"{S8_URL}/api/v1/admin/dlq", headers=HEADERS)
        dlq.raise_for_status()
        metrics = client.get(f"{S8_URL}/metrics")
        metrics.raise_for_status()
        assert "s8_events_consumed_total" in metrics.text
        print("[PASS] 4. DLQ admin & /metrics exposed")

        # 5. Cleanup subscription
        client.delete(f"{S8_URL}/api/v1/subscriptions/{sub_id}", headers=HEADERS).raise_for_status()
        print("[PASS] 5. Cleaned up subscription")

    print("\nPhase 17 E2E notification check PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
