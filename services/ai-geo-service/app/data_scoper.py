"""
data_scoper.py — Enforces the Master Permission Matrix & Pipeline Command Boundaries at the API layer.
Filters state payloads to the scope the requesting role is authorised to see and enforces write permissions.
"""
from typing import Any, Dict, List, Optional, Iterable
from fastapi import HTTPException
from app.auth import get_session

# Scope tiers: roles at or above a tier can see that tier's data
SCOPE_TIERS = {
    "NATIONAL": 0,
    "STATE":    1,
    "DISTRICT": 2,
    "SECTOR":   3,
    "UNIT":     4,
    "SELF":     5,
}

# Minimum scope each role can see for each data category
ROLE_DATA_PERMISSIONS: Dict[str, Dict[str, Any]] = {
    "NDMA-APEX":  {"survivors": "STATE",    "drones": "STATE",  "teams": "STATE",  "audit": "NATIONAL", "interventions": "NATIONAL", "incidents": "NATIONAL", "npnt": "NATIONAL"},
    "NDMA-MON":   {"survivors": "STATE",    "drones": "STATE",  "teams": "STATE",  "audit": "NATIONAL", "interventions": "NATIONAL", "incidents": "NATIONAL", "npnt": None},
    "NDMA-AUD":   {"survivors": None,       "drones": None,     "teams": None,     "audit": "NATIONAL", "interventions": "NATIONAL", "incidents": "NATIONAL", "npnt": None},
    "SDMA-COM":   {"survivors": "SECTOR",   "drones": "SECTOR", "teams": "SECTOR", "audit": "STATE",    "interventions": "STATE",    "incidents": "STATE",    "npnt": None},
    "SEOC-DUTY":  {"survivors": "SECTOR",   "drones": "SECTOR", "teams": "SECTOR", "audit": "STATE",    "interventions": "STATE",    "incidents": "STATE",    "npnt": None},
    "SEOC-MISSN": {"survivors": "SECTOR",   "drones": "SECTOR", "teams": "SECTOR", "audit": "STATE",    "interventions": None,       "incidents": "STATE",    "npnt": None},
    "DEOC-OPS":   {"survivors": None,       "drones": None,     "teams": "SECTOR", "audit": None,       "interventions": None,       "incidents": "DISTRICT", "npnt": None},
    "POL-112":    {"survivors": None,       "drones": None,     "teams": None,     "audit": None,       "interventions": None,       "incidents": "DISTRICT", "npnt": None},
    "BC-IC":      {"survivors": "UNIT",     "drones": "SECTOR", "teams": "UNIT",   "audit": "SECTOR",   "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "BC-SWARM":   {"survivors": "SECTOR",   "drones": "SECTOR", "teams": None,     "audit": "SECTOR",   "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "BC-RESCUE":  {"survivors": "UNIT",     "drones": None,     "teams": "UNIT",   "audit": "SECTOR",   "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "BC-ROUTE":   {"survivors": "SECTOR",   "drones": None,     "teams": None,     "audit": "SECTOR",   "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "BC-COMMS":   {"survivors": None,       "drones": "SECTOR", "teams": "SECTOR", "audit": "SECTOR",   "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "BC-LIAISON": {"survivors": None,       "drones": None,     "teams": "SECTOR", "audit": None,       "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "FLD-CMDR":   {"survivors": "UNIT",     "drones": None,     "teams": "UNIT",   "audit": None,       "interventions": None,       "incidents": "UNIT",     "npnt": None},
    "FLD-RES":    {"survivors": "SELF",     "drones": None,     "teams": None,     "audit": None,       "interventions": None,       "incidents": None,       "npnt": None},
    "MED-COORD":  {"survivors": "SECTOR",   "drones": None,     "teams": "SECTOR", "audit": None,       "interventions": None,       "incidents": "SECTOR",   "npnt": None},
    "IMD-OPS":    {"survivors": None,       "drones": None,     "teams": None,     "audit": None,       "interventions": None,       "incidents": "NATIONAL", "npnt": None},
    "CDAC-ADMIN": {"survivors": None,       "drones": None,     "teams": None,     "audit": "NATIONAL", "interventions": None,       "incidents": None,       "npnt": None},
    "NIC-INFRA":  {"survivors": None,       "drones": None,     "teams": None,     "audit": "NATIONAL", "interventions": None,       "incidents": None,       "npnt": None},
    "DGCA-AUD":   {"survivors": None,       "drones": "STATE",  "teams": None,     "audit": "NATIONAL", "interventions": None,       "incidents": None,       "npnt": "NATIONAL"},
    "WPC-AUD":    {"survivors": None,       "drones": None,     "teams": None,     "audit": "NATIONAL", "interventions": None,       "incidents": None,       "npnt": None},
}

# Fields to strip from survivor data at different scope levels (privacy minimisation)
SURVIVOR_FIELD_MASKS = {
    "NATIONAL": ["lat", "lng", "vitals", "assigned_team", "field_confirming_rescuer_id"],
    "STATE":    ["vitals", "field_confirming_rescuer_id"],
    "SECTOR":   [],
    "UNIT":     [],
    "SELF":     [],
}

# ---------------------------------------------------------------------------
# Pipeline Stage Map: COMMAND vs READ_EXTRA vs MASKED per Role
# ---------------------------------------------------------------------------
PIPELINE_STAGES_CATALOG = [
    {"id": "M12_INFRA",   "short": "M12 Infra",       "name": "Infrastructure & Multi-Tenancy"},
    {"id": "M1_INTAKE",   "short": "M1 Intake/Met",   "name": "112 CAD, DEOC & IMD Hazard Intake"},
    {"id": "M2_TRIAGE",   "short": "M2 AI Triage",    "name": "Deterministic XGBoost Triage & Demand"},
    {"id": "M3_APPROVAL", "short": "M3 ROE/Approve",  "name": "ROE Envelope, Mission Approval & NDMA Ladder"},
    {"id": "R1_GATES",    "short": "Air & RF Gates",  "name": "DGCA NPNT Airspace & WPC 5G Spectrum"},
    {"id": "M4_SWARM",    "short": "M4 Swarm/Dock",   "name": "GARUDA-01, Mother AI Proposals & Sorties"},
    {"id": "M5_FUSION",   "short": "M5 Fusion/COP",   "name": "Multi-Sensor Fusion & Sector COP Twin"},
    {"id": "M6_SURVIVOR", "short": "M6 Survivors",    "name": "Survivor Board & Field Confirm Rule #3"},
    {"id": "M7_ROUTING",  "short": "M7 Safe Routes",  "name": "Hazard-Aware Corridors & Squad Tasking"},
    {"id": "M8_MEDICAL",  "short": "M8 Medical/EMS",  "name": "START Triage, Med-Drones, 108 & Telemed"},
    {"id": "M9_MESH",     "short": "M9 5G Mesh",      "name": "Self-Healing Mesh & Tactical Relays"},
    {"id": "M10_SITREP",  "short": "M10 Dossier",     "name": "SITREP, Liaison & Mission Closure Dossier"},
    {"id": "M11_AUDIT",   "short": "M11 WORM/XAI",    "name": "SHA-256 WORM Ledger, SHAP & DPDP Audit"},
]

# Maps each role -> { "command": [...], "extra": [...] }
ROLE_PIPELINE_BOUNDARIES: Dict[str, Dict[str, List[str]]] = {
    "NDMA-APEX":  {"command": ["M3_APPROVAL", "M10_SITREP"], "extra": ["M1_INTAKE", "M2_TRIAGE", "R1_GATES", "M4_SWARM", "M6_SURVIVOR", "M8_MEDICAL", "M11_AUDIT"]},
    "NDMA-MON":   {"command": [], "extra": ["M1_INTAKE", "M2_TRIAGE", "M3_APPROVAL", "R1_GATES", "M4_SWARM", "M5_FUSION", "M6_SURVIVOR", "M8_MEDICAL", "M9_MESH", "M10_SITREP"]},
    "NDMA-AUD":   {"command": ["M11_AUDIT"], "extra": ["M1_INTAKE", "M2_TRIAGE", "M3_APPROVAL", "R1_GATES", "M4_SWARM", "M6_SURVIVOR", "M10_SITREP", "M12_INFRA"]},
    "CDAC-ADMIN": {"command": ["M12_INFRA", "M11_AUDIT"], "extra": ["M9_MESH"]},
    "NIC-INFRA":  {"command": ["M12_INFRA"], "extra": ["M9_MESH", "M11_AUDIT"]},
    "SDMA-COM":   {"command": ["M3_APPROVAL", "M10_SITREP"], "extra": ["M1_INTAKE", "M2_TRIAGE", "R1_GATES", "M4_SWARM", "M6_SURVIVOR", "M8_MEDICAL"]},
    "SEOC-DUTY":  {"command": ["M1_INTAKE", "M2_TRIAGE", "M10_SITREP"], "extra": ["M3_APPROVAL", "M4_SWARM", "M6_SURVIVOR", "M8_MEDICAL"]},
    "SEOC-MISSN": {"command": ["M3_APPROVAL"], "extra": ["M1_INTAKE", "M2_TRIAGE", "R1_GATES", "M4_SWARM", "M6_SURVIVOR", "M7_ROUTING"]},
    "IMD-OPS":    {"command": ["M1_INTAKE"], "extra": ["M2_TRIAGE", "M3_APPROVAL", "M5_FUSION"]},
    "DGCA-AUD":   {"command": ["R1_GATES"], "extra": ["M3_APPROVAL", "M4_SWARM", "M11_AUDIT"]},
    "WPC-AUD":    {"command": ["R1_GATES"], "extra": ["M9_MESH", "M4_SWARM", "M11_AUDIT"]},
    "DEOC-OPS":   {"command": ["M1_INTAKE", "M10_SITREP"], "extra": ["M2_TRIAGE", "M3_APPROVAL", "M7_ROUTING", "M8_MEDICAL"]},
    "POL-112":    {"command": ["M1_INTAKE"], "extra": ["M3_APPROVAL", "M7_ROUTING", "M8_MEDICAL"]},
    "BC-IC":      {"command": ["M3_APPROVAL", "M4_SWARM", "M10_SITREP"], "extra": ["M2_TRIAGE", "R1_GATES", "M5_FUSION", "M6_SURVIVOR", "M7_ROUTING", "M8_MEDICAL", "M9_MESH"]},
    "BC-SWARM":   {"command": ["M4_SWARM"], "extra": ["M3_APPROVAL", "R1_GATES", "M1_INTAKE", "M5_FUSION", "M6_SURVIVOR", "M9_MESH"]},
    "BC-RESCUE":  {"command": ["M6_SURVIVOR", "M7_ROUTING"], "extra": ["M4_SWARM", "M5_FUSION", "M8_MEDICAL", "M9_MESH"]},
    "BC-ROUTE":   {"command": ["M7_ROUTING"], "extra": ["M1_INTAKE", "M5_FUSION", "M6_SURVIVOR"]},
    "BC-COMMS":   {"command": ["M9_MESH"], "extra": ["M4_SWARM", "R1_GATES", "M7_ROUTING"]},
    "BC-LIAISON": {"command": ["M10_SITREP"], "extra": ["M1_INTAKE", "M5_FUSION", "M7_ROUTING", "M8_MEDICAL"]},
    "MED-COORD":  {"command": ["M8_MEDICAL"], "extra": ["M6_SURVIVOR", "M7_ROUTING", "M4_SWARM", "M1_INTAKE"]},
    "FLD-CMDR":   {"command": ["M7_ROUTING", "M6_SURVIVOR"], "extra": ["M4_SWARM", "M5_FUSION", "M8_MEDICAL", "M9_MESH"]},
    "FLD-RES":    {"command": ["M6_SURVIVOR"], "extra": ["M5_FUSION", "M7_ROUTING", "M8_MEDICAL", "M4_SWARM"]},
}

def get_pipeline_role_map(role: str) -> Dict[str, str]:
    bounds = ROLE_PIPELINE_BOUNDARIES.get(role, {"command": [], "extra": []})
    cmd_set = set(bounds["command"])
    ext_set = set(bounds["extra"])
    out = {}
    for st in PIPELINE_STAGES_CATALOG:
        sid = st["id"]
        if sid in cmd_set:
            out[sid] = "COMMAND"
        elif sid in ext_set:
            out[sid] = "READ_EXTRA"
        else:
            out[sid] = "MASKED"
    return out

def enforce_role_command(
    allowed_roles: Iterable[str],
    x_role: Optional[str] = None,
    x_token: Optional[str] = None,
) -> str:
    """
    Verify that the caller's role is permitted to invoke a command endpoint.
    If X-Token is provided and maps to a valid session, the session role is authoritative.
    If X-Role is provided, verifies membership in allowed_roles.
    Raises HTTP 403 when an unauthorized role attempts a command.
    """
    resolved_role = None
    if x_token:
        sess = get_session(x_token)
        if not sess:
            raise HTTPException(status_code=401, detail="Invalid or expired session token")
        resolved_role = sess["role"]
        if x_role and x_role != resolved_role:
            raise HTTPException(status_code=403, detail=f"Role spoof blocked: token belongs to {resolved_role}, not {x_role}")
    elif x_role:
        resolved_role = x_role

    if resolved_role is None:
        raise HTTPException(status_code=401, detail="X-Role or valid X-Token header required for command actions")

    if resolved_role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Segregation of duties violation: role '{resolved_role}' lacks command authority (allowed: {sorted(allowed_roles)})"
        )
    return resolved_role

def scope_survivors(survivors: List[Dict], role: str, assigned_survivor_ids: Optional[List[str]] = None) -> List[Dict]:
    """Return survivors filtered and masked to the role's data permission level."""
    perm = ROLE_DATA_PERMISSIONS.get(role, {})
    scope = perm.get("survivors")
    if scope is None:
        return []

    result = []
    for s in survivors:
        if scope == "SELF":
            target_ids = assigned_survivor_ids if assigned_survivor_ids is not None else ["SURV-01"]
            if s["id"] not in target_ids:
                continue

        masked = dict(s)
        fields_to_remove = SURVIVOR_FIELD_MASKS.get(scope, [])
        for field in fields_to_remove:
            masked.pop(field, None)
        result.append(masked)

    return result

def scope_drones(drones: List[Dict], role: str) -> List[Dict]:
    perm = ROLE_DATA_PERMISSIONS.get(role, {})
    scope = perm.get("drones")
    if scope is None:
        return []
    if scope in ("STATE", "NATIONAL"):
        return [{"id": d["id"], "kind": d["kind"], "legion": d["legion"], "altitude_m": d["altitude_m"], "state": d["state"], "battery": round(d["battery"], 1)} for d in drones]
    return drones

def scope_teams(teams: List[Dict], role: str) -> List[Dict]:
    perm = ROLE_DATA_PERMISSIONS.get(role, {})
    scope = perm.get("teams")
    if scope is None:
        return []
    if scope in ("STATE", "NATIONAL"):
        return [{"id": t["id"], "agency": t["agency"], "strength": t["strength"], "status": t["status"]} for t in teams]
    return teams

def scope_audit(events: List[Dict], role: str) -> List[Dict]:
    perm = ROLE_DATA_PERMISSIONS.get(role, {})
    scope = perm.get("audit")
    if scope is None:
        return []
    return events

def can_trigger_intervention(role: str) -> bool:
    return role == "NDMA-APEX"

def can_approve_mission(role: str) -> bool:
    return role in ("NDMA-APEX", "SDMA-COM", "SEOC-DUTY", "SEOC-MISSN")

def can_field_confirm(role: str) -> bool:
    return role in ("FLD-CMDR", "FLD-RES", "BC-RESCUE", "BC-IC")

def can_see_triage_ai(role: str) -> bool:
    return role in ("NDMA-APEX", "NDMA-MON", "SDMA-COM", "SEOC-DUTY", "SEOC-MISSN", "BC-IC", "BC-SWARM", "IMD-OPS")

def can_see_npnt(role: str) -> bool:
    return ROLE_DATA_PERMISSIONS.get(role, {}).get("npnt") is not None

def build_widget_manifest(role: str) -> Dict[str, Any]:
    """Return the widget & pipeline manifest for a given role."""
    perm = ROLE_DATA_PERMISSIONS.get(role, {})
    return {
        "role": role,
        "pipeline_stages": get_pipeline_role_map(role),
        "panels": {
            "national_heatmap":       role in ("NDMA-APEX", "NDMA-MON"),
            "state_cop_map":          perm.get("incidents") in ("STATE", "NATIONAL", "DISTRICT", "SECTOR"),
            "sector_cop_map":         perm.get("drones") in ("SECTOR", "UNIT") or role in ("FLD-CMDR", "BC-RESCUE", "BC-ROUTE", "BC-LIAISON"),
            "incident_queue":         role in ("SEOC-DUTY", "DEOC-OPS", "IMD-OPS", "POL-112"),
            "triage_workbench":       can_see_triage_ai(role),
            "mission_approval":       can_approve_mission(role),
            "swarm_controls":         role in ("BC-IC", "BC-SWARM"),
            "legion_panel":           role in ("BC-IC", "BC-SWARM"),
            "survivor_board":         perm.get("survivors") is not None,
            "route_workbench":        role in ("BC-IC", "BC-RESCUE", "BC-ROUTE", "FLD-CMDR"),
            "field_confirm_button":   can_field_confirm(role),
            "medical_triage":         role in ("MED-COORD", "BC-IC"),
            "med_drone_dispatch":     role == "MED-COORD",
            "ems_handover":           role in ("MED-COORD", "BC-IC"),
            "comms_mesh_board":       role in ("BC-IC", "BC-COMMS", "WPC-AUD"),
            "drone_telemetry":        perm.get("drones") is not None,
            "battery_dock_panel":     role in ("BC-IC", "BC-SWARM"),
            "imd_hazard_feed":        role == "IMD-OPS",
            "cap_alert_publisher":    role == "IMD-OPS",
            "npnt_flight_log":        can_see_npnt(role),
            "airspace_conflict_map":  role == "DGCA-AUD",
            "wpc_spectrum_board":     role in ("WPC-AUD", "BC-COMMS"),
            "police_cordon_board":    role in ("POL-112", "DEOC-OPS", "MED-COORD"),
            "worm_audit_log":         perm.get("audit") is not None,
            "hash_chain_verifier":    role in ("NDMA-AUD", "CDAC-ADMIN"),
            "xai_explainability":     role in ("NDMA-AUD", "CDAC-ADMIN"),
            "audit_export":           role in ("NDMA-AUD", "CDAC-ADMIN"),
            "ndma_intervention_ladder": can_trigger_intervention(role),
            "intervention_read":      role in ("NDMA-MON", "NDMA-AUD", "SDMA-COM", "SEOC-DUTY"),
            "sitrep_feed":            perm.get("incidents") is not None,
            "sitrep_composer":        role in ("SEOC-DUTY", "SEOC-MISSN", "SDMA-COM", "BC-IC", "BC-LIAISON", "FLD-CMDR"),
            "platform_admin":         role in ("CDAC-ADMIN", "NIC-INFRA"),
            "sos_button":             role in ("FLD-CMDR", "FLD-RES"),
            "my_task_card":           role == "FLD-RES",
            "team_roster":            role in ("FLD-CMDR", "BC-IC", "BC-RESCUE"),
            "resource_liaison_log":   role in ("BC-LIAISON", "DEOC-OPS", "SEOC-DUTY"),
        },
        "data_scopes": {k: v for k, v in perm.items() if v is not None},
        "write_access": {
            "interventions":   can_trigger_intervention(role),
            "field_confirm":   can_field_confirm(role),
            "mission_approve": can_approve_mission(role),
            "mission_execute": role in ("BC-IC", "BC-SWARM"),
            "cap_alert":       role == "IMD-OPS",
            "intake_submit":   role in ("DEOC-OPS", "IMD-OPS", "POL-112", "FLD-CMDR"),
            "medical_handover": role in ("MED-COORD",),
            "sitrep_publish":  role in ("SEOC-DUTY", "SEOC-MISSN", "SDMA-COM", "BC-IC", "BC-LIAISON"),
            "spectrum_alloc":  role == "WPC-AUD",
            "corridor_cordon": role in ("POL-112",),
            "break_glass":     role == "CDAC-ADMIN",
        }
    }
