"""
auth.py — Session token issuance, 22-role metadata, and separated frontend routing.
Phase 1 uses PIN-based authentication. Phase 2+ replaces with Keycloak OIDC JWT parsing.
"""
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, List

# ---------------------------------------------------------------------------
# Role → Separated Frontend Route Mapping (22 Individual Frontends)
# ---------------------------------------------------------------------------
ROLE_CONSOLE_MAP: Dict[str, str] = {
    "NDMA-APEX":  "/apps/ndma-apex/",
    "NDMA-MON":   "/apps/ndma-mon/",
    "NDMA-AUD":   "/apps/ndma-audit/",
    "SDMA-COM":   "/apps/sdma-state/",
    "SEOC-DUTY":  "/apps/seoc-duty/",
    "SEOC-MISSN": "/apps/seoc-mission/",
    "DEOC-OPS":   "/apps/deoc-district/",
    "POL-112":    "/apps/pol-112/",
    "BC-IC":      "/apps/bc-ic/",
    "BC-SWARM":   "/apps/bc-swarm/",
    "BC-RESCUE":  "/apps/bc-rescue/",
    "BC-ROUTE":   "/apps/bc-route/",
    "BC-COMMS":   "/apps/bc-comms/",
    "BC-LIAISON": "/apps/bc-liaison/",
    "FLD-CMDR":   "/apps/fld-cmdr/",
    "FLD-RES":    "/apps/fld-res/",
    "MED-COORD":  "/apps/med-coord/",
    "IMD-OPS":    "/apps/imd-ops/",
    "DGCA-AUD":   "/apps/dgca-aud/",
    "WPC-AUD":    "/apps/wpc-aud/",
    "CDAC-ADMIN": "/apps/cdac-admin/",
    "NIC-INFRA":  "/apps/nic-infra/",
}

# Backward-compatible mapping for legacy /console/<slug> routes
LEGACY_CONSOLE_ROUTE_MAP: Dict[str, str] = {
    "ndma":     "/apps/ndma-apex/",
    "state":    "/apps/seoc-duty/",
    "district": "/apps/deoc-district/",
    "basecamp": "/apps/bc-ic/",
    "field":    "/apps/fld-cmdr/",
    "rescuer":  "/apps/fld-res/",
    "medical":  "/apps/med-coord/",
    "imd":      "/apps/imd-ops/",
    "dgca":     "/apps/dgca-aud/",
    "audit":    "/apps/ndma-audit/",
    "admin":    "/apps/cdac-admin/",
}

# Role display names, organization affiliations, pipeline command summaries & UI accents
ROLE_META: Dict[str, Dict] = {
    "NDMA-APEX":  {"label": "NDMA Apex Authority",          "org": "NDMA",             "tier": 0, "color": "#6B21A8", "commands": "M3 Intervention Ladder (Observe/Advise/Override/Lock), National Assets, SDRF Funds"},
    "NDMA-MON":   {"label": "NDMA Monitoring Cell",         "org": "NDMA",             "tier": 0, "color": "#7E22CE", "commands": "Read-Only National Watchtower (M1–M10 Escalation & SLA Monitoring)"},
    "NDMA-AUD":   {"label": "NDMA Audit Cell",              "org": "NDMA",             "tier": 0, "color": "#5B21B6", "commands": "M11 WORM SHA-256 Chain Verification, XAI SHAP Inspection, DPDP Privacy Audit"},
    "CDAC-ADMIN": {"label": "C-DAC Platform Administrator", "org": "C-DAC",            "tier": 0, "color": "#1E293B", "commands": "M12 Break-Glass Elevation, M13 Golden Scenario Drills, System Audit"},
    "NIC-INFRA":  {"label": "NIC Infrastructure Admin",     "org": "NIC",              "tier": 0, "color": "#334155", "commands": "M12 Cloud/k3s Node Residency, Performance Cache & Backhaul Health"},
    "SDMA-COM":   {"label": "State Commissioner (SDMA)",    "org": "State Govt",       "tier": 1, "color": "#1E3A8A", "commands": "M3 State Apex Mission Sign-Off, State SDRF Release, M10 Official SITREP"},
    "SEOC-DUTY":  {"label": "SEOC Duty Officer",            "org": "State EOC",        "tier": 1, "color": "#1D4ED8", "commands": "M1 Intake Cluster Review, M2 Deterministic AI Triage, M10 SITREP Draft"},
    "SEOC-MISSN": {"label": "SEOC Mission Officer",         "org": "State EOC",        "tier": 1, "color": "#2563EB", "commands": "M3 Mission Creation, ROE Envelope Binding & Swarm Quota Allocation"},
    "IMD-OPS":    {"label": "IMD Operations Officer",       "org": "IMD",              "tier": 1, "color": "#0E7490", "commands": "M1 Hydro-Met CAP 1.2 Multi-Hazard Alerts, DWR Radar, AWS & CWC Flood Watch"},
    "DGCA-AUD":   {"label": "DGCA Airspace Auditor",        "org": "DGCA / MoCA",      "tier": 1, "color": "#0F766E", "commands": "Airspace Regulatory Gate: Digital Sky NPNT Permits, NOTAM TFR & CCJ Buffer"},
    "WPC-AUD":    {"label": "WPC Spectrum Auditor",         "org": "WPC / DoT",        "tier": 1, "color": "#115E59", "commands": "Spectrum Regulatory Gate: 5G SA / Sub-GHz / mmWave Drone Mesh Bands"},
    "DEOC-OPS":   {"label": "DEOC Operations Officer",      "org": "District EOC",     "tier": 2, "color": "#0369A1", "commands": "M1 District Ground Intake, Bridge/Road Breaches, Aapda Mitra & Shelters"},
    "POL-112":    {"label": "112 ERSS Police Dispatcher",   "org": "ERSS 112 / Police","tier": 2, "color": "#1E40AF", "commands": "M1 112 CAD Emergency Calls, Police Perimeter Cordon & Ambulance Corridor"},
    "BC-IC":      {"label": "Incident Commander",           "org": "Base Camp",        "tier": 2, "color": "#065F46", "commands": "M3→M4 Mission Execution & Closure, Tactical Camp Supervision, SOS Escalation"},
    "BC-SWARM":   {"label": "Swarm Operator",               "org": "Base Camp",        "tier": 2, "color": "#047857", "commands": "M4 Central Mother AI Proposals, Legions, Sorties & Inductive Dock Rotation"},
    "BC-RESCUE":  {"label": "Rescue Coordinator",           "org": "Base Camp",        "tier": 2, "color": "#059669", "commands": "M6 Survivor Detection Board, Extrication Team Assignment & Escalations"},
    "BC-ROUTE":   {"label": "Route Planning Officer",       "org": "Base Camp",        "tier": 2, "color": "#0D9488", "commands": "M7 Hazard-Aware Safe-Path Routing, Ridge Corridors & Stretcher LZ Selection"},
    "BC-COMMS":   {"label": "Communications Officer",       "org": "Base Camp",        "tier": 2, "color": "#0284C7", "commands": "M9 5G Self-Healing Mesh, Tactical Relay Deployment & Edge Outbox Sync"},
    "BC-LIAISON": {"label": "Inter-Agency Liaison",         "org": "Base Camp",        "tier": 2, "color": "#0F766E", "commands": "M10 Army Sappers / PWD / KSEB / Forest Requisitions & Field Liaison SITREP"},
    "MED-COORD":  {"label": "Medical Coordinator",          "org": "108 EMS / Health", "tier": 2, "color": "#9F1239", "commands": "M8 START Triage, Med-Drone Drops, 108/ALH Medivac, ICU Beds & Telemedicine"},
    "FLD-CMDR":   {"label": "Field Commander (NDRF/SDRF)",  "org": "Field Unit",       "tier": 3, "color": "#92400E", "commands": "M7 Ground Squads & Stretcher LZs, Tactical Pings, M6 Field Confirm, M8 Triage"},
    "FLD-RES":    {"label": "Rescuer",                      "org": "Field Unit",       "tier": 3, "color": "#B45309", "commands": "M6 Assigned Extrication Checklist & Rule #3 Confirm Safe, 3s Hold Emergency SOS"},
}

# Phase 1: Standardized PIN credentials for all 22 roles
ROLE_PINS: Dict[str, str] = {
    "NDMA-APEX":  "1001",
    "NDMA-MON":   "1002",
    "NDMA-AUD":   "1003",
    "SDMA-COM":   "2001",
    "SEOC-DUTY":  "2002",
    "SEOC-MISSN": "2003",
    "DEOC-OPS":   "3001",
    "BC-IC":      "4001",
    "BC-SWARM":   "4002",
    "BC-RESCUE":  "4003",
    "BC-ROUTE":   "4004",
    "BC-COMMS":   "4005",
    "BC-LIAISON": "4006",
    "FLD-CMDR":   "5001",
    "FLD-RES":    "5002",
    "MED-COORD":  "6001",
    "IMD-OPS":    "7001",
    "POL-112":    "7002",
    "CDAC-ADMIN": "8001",
    "NIC-INFRA":  "8002",
    "DGCA-AUD":   "9001",
    "WPC-AUD":    "9002",
}

# In-memory session store (replace with Redis in production)
_sessions: Dict[str, Dict] = {}

def authenticate(role: str, pin: str) -> Optional[str]:
    """Validate PIN for role; return session token or None."""
    if ROLE_PINS.get(role) == pin:
        token = secrets.token_hex(32)
        _sessions[token] = {
            "role": role,
            "issued_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat(),
        }
        return token
    return None

def get_session(token: str) -> Optional[Dict]:
    """Return session dict if valid and not expired."""
    session = _sessions.get(token)
    if not session:
        return None
    expires = datetime.fromisoformat(session["expires_at"])
    if datetime.now(timezone.utc) > expires:
        del _sessions[token]
        return None
    return session

def get_console_route(role: str) -> str:
    return ROLE_CONSOLE_MAP.get(role, "/")

def get_role_meta(role: str) -> Dict:
    return ROLE_META.get(role, {"label": role, "org": "Unknown", "tier": 99, "color": "#374151", "commands": ""})

def list_all_roles_directory() -> List[Dict]:
    """Return complete 22-role directory for portal login & RBAC introspection."""
    out = []
    for role_code, meta in ROLE_META.items():
        out.append({
            "role": role_code,
            "route": ROLE_CONSOLE_MAP.get(role_code, "/"),
            **meta,
        })
    return out
