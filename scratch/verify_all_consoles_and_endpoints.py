import urllib.request
import urllib.error
import json
import sys
import time

def check_url(url, desc, headers=None):
    try:
        hdrs = {'User-Agent': 'Mozilla/5.0', **(headers or {})}
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = resp.status
            content = resp.read()
            length = len(content)
            is_json = False
            try:
                json.loads(content)
                is_json = True
            except Exception:
                pass
            print(f"  [OK] {desc:40} -> HTTP {status} ({length} bytes) {'[JSON]' if is_json else '[HTML]'}")
            return True
    except Exception as e:
        print(f"  [FAIL] {desc:40} -> {e}")
        return False

def main():
    base = "http://127.0.0.1:8000"
    print("Testing server responsiveness at", base)
    for _ in range(15):
        try:
            with urllib.request.urlopen(base + "/api/v1/system/status", timeout=2) as resp:
                if resp.status == 200:
                    print("Server is responsive!\n")
                    break
        except Exception:
            time.sleep(1)
    else:
        print("Server did not respond within timeout.")
        sys.exit(1)

    print("--- 1. Testing All 22 Separated Agency Frontends + Portal Login ---")
    apps = [
        ("/", "Portal Login Gateway"),
        ("/apps/ndma-apex/", "Tier 0: NDMA-APEX"),
        ("/apps/ndma-mon/", "Tier 0: NDMA-MON (Watchtower)"),
        ("/apps/ndma-audit/", "Tier 0: NDMA-AUD (WORM Audit)"),
        ("/apps/cdac-admin/", "Tier 0: CDAC-ADMIN"),
        ("/apps/nic-infra/", "Tier 0: NIC-INFRA"),
        ("/apps/sdma-state/", "Tier 1: SDMA-COM"),
        ("/apps/seoc-duty/", "Tier 1: SEOC-DUTY"),
        ("/apps/seoc-mission/", "Tier 1: SEOC-MISSN"),
        ("/apps/imd-ops/", "Tier 1: IMD-OPS"),
        ("/apps/dgca-aud/", "Tier 1: DGCA-AUD"),
        ("/apps/wpc-aud/", "Tier 1: WPC-AUD"),
        ("/apps/deoc-district/", "Tier 2: DEOC-OPS"),
        ("/apps/pol-112/", "Tier 2: POL-112"),
        ("/apps/bc-ic/", "Tier 2: BC-IC"),
        ("/apps/bc-swarm/", "Tier 2: BC-SWARM"),
        ("/apps/bc-rescue/", "Tier 2: BC-RESCUE"),
        ("/apps/bc-route/", "Tier 2: BC-ROUTE"),
        ("/apps/bc-comms/", "Tier 2: BC-COMMS"),
        ("/apps/bc-liaison/", "Tier 2: BC-LIAISON"),
        ("/apps/med-coord/", "Tier 2: MED-COORD"),
        ("/apps/fld-cmdr/", "Tier 3: FLD-CMDR"),
        ("/apps/fld-res/", "Tier 3: FLD-RES"),
        ("/shared/resq-sdk.js", "Shared Frontend SDK"),
    ]
    fails = 0
    for path, name in apps:
        if not check_url(base + path, name):
            fails += 1

    print("\n--- 2. Testing Role-Scoped Pipeline Context & Specialist Endpoints ---")
    endpoints = [
        ("/api/v1/roles/directory", "22-Role Directory", None),
        ("/api/v1/pipeline/context", "Pipeline Context (NDMA-APEX)", {"X-Role": "NDMA-APEX"}),
        ("/api/v1/pipeline/context", "Pipeline Context (IMD-OPS)", {"X-Role": "IMD-OPS"}),
        ("/api/v1/pipeline/context", "Pipeline Context (FLD-RES)", {"X-Role": "FLD-RES"}),
        ("/api/v1/wpc/spectrum-status", "WPC RF Spectrum Status", None),
        ("/api/v1/police/cordon-status", "Police 112 Cordon Status", None),
        ("/api/v1/liaison/requests", "Base Camp Liaison Log", None),
        ("/api/v1/imd/cap-alerts", "IMD CAP 1.2 Alerts", None),
        ("/api/v1/intake/clusters", "M1 Intake Clusters", None),
        ("/api/v1/national/overview", "National Overview & Assets", None),
        ("/api/v1/state/districts", "State District Threats", None),
        ("/api/v1/state/shelters", "State Relief Camp Census", None),
        ("/api/v1/district/infrastructure", "District Bridge/Road Status", None),
        ("/api/v1/field/teams", "Field Ground Teams GPS", None),
        ("/api/v1/imd/radar-data", "IMD Doppler & River Gauges", None),
        ("/api/v1/medical/transport-fleet", "108 ALS & Air Medivac", None),
        ("/api/v1/dgca/airspace-status", "DGCA TFR & Civil Buffer", None),
        ("/api/v1/admin/perf-metrics", "Admin Latency & Cache Stats", None),
    ]
    for path, name, hdrs in endpoints:
        if not check_url(base + path, name, hdrs):
            fails += 1

    print(f"\nTotal Checks: {len(apps) + len(endpoints)} (Failed: {fails})")
    sys.exit(0 if fails == 0 else 1)

if __name__ == "__main__":
    main()
