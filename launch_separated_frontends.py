"""
launch_separated_frontends.py — Optional Standalone Multi-Port Frontend Runner.
Starts the FastAPI backend on :8000 and serves each Tier/Agency frontend independently
so agency groups can also be accessed on isolated origin ports:
  :8000 -> Backend API + Unified Gateway
  :8100 -> Portal Login Gateway
  :8101 -> Tier 0 National (NDMA-APEX / NDMA-MON / NDMA-AUD / CDAC-ADMIN / NIC-INFRA)
  :8102 -> Tier 1 State & Regulators (SDMA / SEOC / IMD / DGCA / WPC)
  :8103 -> Tier 2 District, Police-112, Base Camp & Medical
  :8104 -> Tier 3 Field Commander & Rescuer HUD
"""
import functools
import http.server
import os
import socketserver
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.abspath(__file__))
FRONTENDS = os.path.join(ROOT, "frontends")

class MultiTierHandler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        clean = path.split("?")[0].split("#")[0]
        if clean.startswith("/shared/"):
            rel = clean.lstrip("/")
            return os.path.join(FRONTENDS, rel)
        return super().translate_path(path)

def serve_dir(directory: str, port: int, name: str):
    handler = functools.partial(MultiTierHandler, directory=directory)
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", port), handler)
    print(f"  [FRONTEND] {name:38} -> http://127.0.0.1:{port}/?api=http://127.0.0.1:8000")
    httpd.serve_forever()

if __name__ == "__main__":
    print("=" * 68)
    print("  ResQAnBeeX Multi-Port Separated Frontends + Core Backend")
    print("=" * 68)
    backend = subprocess.Popen([sys.executable, os.path.join(ROOT, "run_project.py")])

    mounts = [
        (os.path.join(FRONTENDS, "portal-login"),         8100, "Portal Login Gateway"),
        (os.path.join(FRONTENDS, "tier0-national"),       8101, "Tier 0 National (NDMA/Audit/Admin)"),
        (os.path.join(FRONTENDS, "tier1-state-agencies"), 8102, "Tier 1 State, IMD, DGCA & WPC"),
        (os.path.join(FRONTENDS, "tier2-district-camp"),  8103, "Tier 2 DEOC, 112, BaseCamp & EMS"),
        (os.path.join(FRONTENDS, "tier3-field"),          8104, "Tier 3 Field Commander & Rescuer"),
    ]
    threads = []
    for folder, port, label in mounts:
        t = threading.Thread(target=serve_dir, args=(folder, port, label), daemon=True)
        t.start()
        threads.append(t)

    try:
        backend.wait()
    except KeyboardInterrupt:
        backend.terminate()
