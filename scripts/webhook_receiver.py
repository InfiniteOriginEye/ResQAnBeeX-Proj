"""Sample standalone HTTP webhook receiver for testing S8 Notification Service.

Uses Python stdlib only. Verifies X-ResQ-Signature when --secret is provided.

Usage:
    python scripts/webhook_receiver.py --port 9999 --secret shared-secret-for-s8-test
    python scripts/webhook_receiver.py --port 9999 --fail-mode 500
    python scripts/webhook_receiver.py --port 9999 --fail-once
"""

import argparse
import hashlib
import hmac
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def _build_handler(secret: str | None, fail_mode: int, fail_once: bool, output_path: Path | None):
    state = {"received": 0, "delivered": 0, "failed": 0, "seen_ids": set()}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            sig = self.headers.get("X-ResQ-Signature")
            deliv_id = self.headers.get("X-ResQ-Delivery-ID", "")
            state["received"] += 1

            sig_ok = None
            if secret:
                expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
                sig_ok = bool(sig) and hmac.compare_digest(sig.strip().lower(), expected.lower())

            should_fail = fail_mode >= 400
            if fail_once and deliv_id and deliv_id not in state["seen_ids"]:
                state["seen_ids"].add(deliv_id)
                should_fail = True
            elif fail_once:
                should_fail = False

            code = fail_mode if (should_fail and fail_mode >= 400) else (500 if should_fail else 200)
            if code < 400:
                state["delivered"] += 1
            else:
                state["failed"] += 1

            record = {
                "path": self.path,
                "delivery_id": deliv_id,
                "signature": sig,
                "signature_valid": sig_ok,
                "status_returned": code,
                "body": json.loads(raw_body.decode("utf-8", errors="replace") or "{}"),
            }
            line = json.dumps(record, ensure_ascii=False)
            print(line, flush=True)
            if output_path is not None:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with output_path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")

            self.send_response(code)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok" if code < 400 else b"simulated error")

        def log_message(self, _fmt: str, *_args) -> None:
            return None

    return Handler, state


def main() -> int:
    parser = argparse.ArgumentParser(description="Sample S8 webhook receiver")
    parser.add_argument("--port", type=int, default=9999)
    parser.add_argument("--secret", default=None)
    parser.add_argument("--fail-mode", type=int, default=200)
    parser.add_argument("--fail-once", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    handler_cls, state = _build_handler(args.secret, args.fail_mode, args.fail_once, args.output)
    server = HTTPServer(("0.0.0.0", args.port), handler_cls)
    print(f"listening on port {args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print(
            f"Summary: received={state['received']} delivered={state['delivered']} "
            f"failed={state['failed']}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
