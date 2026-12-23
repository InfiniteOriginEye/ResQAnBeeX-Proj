import asyncio
import hashlib
import json
import math
import os
import random
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Auth, Role Scoping & Decoupled Frontend Directory
# ---------------------------------------------------------------------------
from app.auth import authenticate, get_session, get_console_route, get_role_meta, ROLE_CONSOLE_MAP, LEGACY_CONSOLE_ROUTE_MAP, list_all_roles_directory
from app.data_scoper import (
    scope_survivors, scope_drones, scope_teams, scope_audit, build_widget_manifest,
    PIPELINE_STAGES_CATALOG, get_pipeline_role_map, enforce_role_command
)
from app.triage import calculate_triage_score, TriageInput, TriageResult
from app.intake import cluster_reports, RawIncidentReport, IncidentCluster
from app.routing import calculate_safe_route, SafeRouteRequest, SafeRouteResponse, GeoPoint

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
FRONTENDS_DIR = os.path.join(PROJECT_ROOT, "frontends")

SEPARATED_FRONTEND_DIRS: Dict[str, str] = {
    "portal-login":  os.path.join(FRONTENDS_DIR, "portal-login"),
    "ndma-apex":     os.path.join(FRONTENDS_DIR, "tier0-national", "ndma-apex"),
    "ndma-mon":      os.path.join(FRONTENDS_DIR, "tier0-national", "ndma-mon"),
    "ndma-audit":    os.path.join(FRONTENDS_DIR, "tier0-national", "ndma-audit"),
    "cdac-admin":    os.path.join(FRONTENDS_DIR, "tier0-national", "cdac-admin"),
    "nic-infra":     os.path.join(FRONTENDS_DIR, "tier0-national", "nic-infra"),
    "sdma-state":    os.path.join(FRONTENDS_DIR, "tier1-state-agencies", "sdma-state"),
    "seoc-duty":     os.path.join(FRONTENDS_DIR, "tier1-state-agencies", "seoc-duty"),
    "seoc-mission":  os.path.join(FRONTENDS_DIR, "tier1-state-agencies", "seoc-mission"),
    "imd-ops":       os.path.join(FRONTENDS_DIR, "tier1-state-agencies", "imd-ops"),
    "dgca-aud":      os.path.join(FRONTENDS_DIR, "tier1-state-agencies", "dgca-aud"),
    "wpc-aud":       os.path.join(FRONTENDS_DIR, "tier1-state-agencies", "wpc-aud"),
    "deoc-district": os.path.join(FRONTENDS_DIR, "tier2-district-camp", "deoc-district"),
    "pol-112":       os.path.join(FRONTENDS_DIR, "tier2-district-camp", "pol-112"),
    "bc-ic":         os.path.join(FRONTENDS_DIR, "tier2-district-camp", "bc-ic"),
    "bc-swarm":      os.path.join(FRONTENDS_DIR, "tier2-district-camp", "bc-swarm"),
    "bc-rescue":     os.path.join(FRONTENDS_DIR, "tier2-district-camp", "bc-rescue"),
    "bc-route":      os.path.join(FRONTENDS_DIR, "tier2-district-camp", "bc-route"),
    "bc-comms":      os.path.join(FRONTENDS_DIR, "tier2-district-camp", "bc-comms"),
    "bc-liaison":    os.path.join(FRONTENDS_DIR, "tier2-district-camp", "bc-liaison"),
    "med-coord":     os.path.join(FRONTENDS_DIR, "tier2-district-camp", "med-coord"),
    "fld-cmdr":      os.path.join(FRONTENDS_DIR, "tier3-field", "fld-cmdr"),
    "fld-res":       os.path.join(FRONTENDS_DIR, "tier3-field", "fld-res"),
}

# ---------------------------------------------------------------------------
# Rules of Engagement (ROE) Templates & Auto-Approve SLA Config (Vol. II Sec 7.3)
# ---------------------------------------------------------------------------
ROE_TEMPLATES = {
    "ROE-STANDARD-SAR-V1": {
        "id": "ROE-STANDARD-SAR-V1",
        "name": "Standard Autonomous SAR (Day / Clear)",
        "max_altitude_m": 120,
        "max_radius_km": 2.5,
        "autonomy_level": "LEVEL_1_SUPERVISED",
        "human_gate_required": True,
        "allowed_payloads": ["4K_RGB", "LIDAR", "THERMAL", "ACOUSTIC", "FIRST_AID_AED"],
        "min_battery_dock_reserve": 25.0,
        "max_wind_speed_ms": 15.0,
        "description": "Permits full Ant and Bee saturation sweep within defined geofence; human approval required for survivor extraction."
    },
    "ROE-SEVERE-WEATHER-RESTRICTED": {
        "id": "ROE-SEVERE-WEATHER-RESTRICTED",
        "name": "Severe Hydro-Meteorological Restricted (Rain > 50mm/hr)",
        "max_altitude_m": 60,
        "max_radius_km": 1.2,
        "autonomy_level": "LEVEL_0_HUMAN_DIRECTED",
        "human_gate_required": True,
        "allowed_payloads": ["THERMAL", "ULTRASONIC", "EMERGENCY_COMMS"],
        "min_battery_dock_reserve": 40.0,
        "max_wind_speed_ms": 10.0,
        "description": "High hazard envelope; speeds reduced by 50%, tethered or low-altitude scouting only."
    },
    "ROE-NIGHT-THERMAL-VOID": {
        "id": "ROE-NIGHT-THERMAL-VOID",
        "name": "Night Sub-Surface Thermal & Void Exploration",
        "max_altitude_m": 80,
        "max_radius_km": 1.5,
        "autonomy_level": "LEVEL_1_SUPERVISED",
        "human_gate_required": True,
        "allowed_payloads": ["THERMAL", "VIBRATION", "ULTRASONIC", "INFRARED_BEACON"],
        "min_battery_dock_reserve": 30.0,
        "max_wind_speed_ms": 12.0,
        "description": "Optical cameras in standby; Ant Drones prioritize structural void space life detection."
    }
}

SLA_TIMEOUTS_SECONDS = {
    "LEVEL_1": 300,   # 5 mins for Level 1 catastrophic
    "LEVEL_2": 900,   # 15 mins for Level 2 severe
    "LEVEL_3": 1800,  # 30 mins for Level 3 moderate
    "HIGH": 900,
    "CRITICAL": 300,
    "MEDIUM": 1800,
}

app = FastAPI(
    title="ResQAnBeeX — Swarm Command & Control (SC&C)",
    description="Unified Autonomous Drone Rescue Platform Backend & Simulation Server",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Cryptographic WORM Audit Lake
# ---------------------------------------------------------------------------
class AuditChain:
    def __init__(self):
        self.chain: List[Dict[str, Any]] = []
        self.genesis_hash = "0" * 64
        self._record_genesis()

    def _record_genesis(self):
        genesis_event = {
            "event_id": "EVT-000000",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor_id": "SYSTEM_ROOT",
            "actor_role": "SYSTEM",
            "tenant_id": "NDMA_ROOT",
            "scope": "NATIONAL",
            "action": "SYSTEM_INITIALIZED",
            "target_entity_id": "ROOT",
            "payload_summary": {"msg": "ResQAnBeeX WORM Audit Lake Initialized"},
            "previous_hash": self.genesis_hash,
        }
        genesis_event["current_hash"] = self._compute_hash(genesis_event)
        self.chain.append(genesis_event)

    def log(self, actor_id: str, actor_role: str, tenant_id: str, scope: str, action: str, target_id: str, payload: dict):
        prev_hash = self.chain[-1]["current_hash"]
        event = {
            "event_id": f"EVT-{len(self.chain):06d}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor_id": actor_id,
            "actor_role": actor_role,
            "tenant_id": tenant_id,
            "scope": scope,
            "action": action,
            "target_entity_id": target_id,
            "payload_summary": payload,
            "previous_hash": prev_hash,
        }
        event["current_hash"] = self._compute_hash(event)
        self.chain.append(event)
        return event

    def _compute_hash(self, event: dict) -> str:
        serialized = json.dumps({k: v for k, v in event.items() if k != "current_hash"}, sort_keys=True)
        return hashlib.sha256(serialized.encode()).hexdigest()

    def verify_integrity(self) -> Dict[str, Any]:
        for i in range(1, len(self.chain)):
            curr = self.chain[i]
            prev = self.chain[i - 1]
            if curr["previous_hash"] != prev["current_hash"]:
                return {"valid": False, "compromised_at_index": i}
            recalculated = self._compute_hash(curr)
            if curr["current_hash"] != recalculated:
                return {"valid": False, "tampered_at_index": i}
        return {"valid": True, "event_count": len(self.chain), "latest_hash": self.chain[-1]["current_hash"]}

audit_lake = AuditChain()

# ---------------------------------------------------------------------------
# In-Memory State & Simulation Scenario (Wayanad Disaster Zone)
# ---------------------------------------------------------------------------
EPICENTER = {"lat": 11.5280, "lng": 76.1685, "name": "Meppadi, Wayanad, Kerala"}
BASE_CAMP_POS = {"lat": 11.5120, "lng": 76.1550, "name": "Forward Base Camp Alpha"}

state = {
    "system_status": "OPERATIONAL",
    "degraded_mode": False,
    "simulation_running": False,
    "simulation_tick": 0,
    "ndma_intervention": {
        "step": "OBSERVE",
        "lock_active": False,
        "advisory_notes": ["Monitor catchment basin for potential secondary landslides."],
        "override_active": False,
        "review_pending": False,
    },
    "incident": {
        "id": "INC-2026-WYND-001",
        "title": "Wayanad Slope Debris Inundation & Flash Mudslide",
        "type": "LANDSLIDE",
        "severity": "LEVEL_2",
        "phase": "SWARM_DEPLOYMENT",
        "location": EPICENTER,
        "safe_zone_radius_m": 750,
        "warning_radius_m": 1500,
        "triage_score": 88.4,
        "ai_brief": "Heavy rainfall induced debris flow impacting residential clusters. Sector 1 & Sector 2 require immediate sub-surface thermal sweep. Est. 12-25 trapped individuals.",
        "demand_list": {
            "mother_drones": 1,
            "legions": 2,
            "ant_drones": 60,
            "bee_drones": 60,
            "med_drones": 16,
            "relay_drones": 6,
            "human_rescue_teams": 4,
            "backup_teams_on_standby": 2,
        }
    },
    "mother_drone": {
        "id": "GARUDA-01",
        "name": "Mother Drone 01 (Airborne HQ)",
        "lat": 11.5180,
        "lng": 76.1620,
        "altitude_m": 120.0,
        "battery": 94.5,
        "solar_charging_active": True,
        "endurance_hours_remaining": 68.2,
        "hangar_inventory": 850,
        "status": "ON_STATION",
    },
    "legions": [
        {
            "id": "LEGION-ALPHA",
            "name": "Legion Alpha (North Debris Field)",
            "specialization": "SEARCH_AND_RESCUE",
            "center": {"lat": 11.5320, "lng": 76.1690},
            "radius_m": 400,
            "active_ants": 30,
            "active_bees": 30,
            "coverage_percent": 34.0,
            "status": "SWEEPING"
        },
        {
            "id": "LEGION-BETA",
            "name": "Legion Beta (South Riverine Inflow)",
            "specialization": "MEDICAL_AND_EXTRACTION",
            "center": {"lat": 11.5240, "lng": 76.1660},
            "radius_m": 350,
            "active_ants": 30,
            "active_bees": 30,
            "coverage_percent": 28.5,
            "status": "SWEEPING"
        }
    ],
    "survivors": [
        {
            "id": "SURV-01",
            "lat": 11.5315,
            "lng": 76.1702,
            "altitude_m": 820.0,
            "tier": "CONFIRMED",
            "status": "DETECTED",
            "urgency": "RED_CRITICAL",
            "detected_by": "Ant-Drone-07 (Thermal + Vibration)",
            "depth_meters": 1.2,
            "vitals": "Heartbeat detected (98 bpm), shallow respiration",
            "language": "Malayalam",
            "assigned_team": "NDRF-Alpha-Team-2",
            "confirmed_by_field": False,
            "timestamp": "2026-11-09T18:14:00Z"
        },
        {
            "id": "SURV-02",
            "lat": 11.5298,
            "lng": 76.1678,
            "altitude_m": 815.0,
            "tier": "CONFIRMED",
            "status": "IN_RESCUE",
            "urgency": "YELLOW_INJURED",
            "detected_by": "Bee-Drone-12 (4K CV human shape)",
            "depth_meters": 0.0,
            "vitals": "Conscious, left limb trauma, AED pre-staged",
            "language": "Malayalam / Tamil",
            "assigned_team": "SDRF-Bravo-Team-1",
            "confirmed_by_field": False,
            "timestamp": "2026-11-09T18:22:15Z"
        },
        {
            "id": "SURV-03",
            "lat": 11.5238,
            "lng": 76.1652,
            "altitude_m": 795.0,
            "tier": "LIKELY",
            "status": "DETECTED",
            "urgency": "YELLOW_INJURED",
            "detected_by": "Ant-Drone-24 (Acoustic faint call)",
            "depth_meters": 2.1,
            "vitals": "Intermittent vocal distress, void space stable",
            "language": "Malayalam",
            "assigned_team": None,
            "confirmed_by_field": False,
            "timestamp": "2026-11-09T18:35:40Z"
        },
        {
            "id": "SURV-04",
            "lat": 11.5342,
            "lng": 76.1720,
            "altitude_m": 840.0,
            "tier": "POSSIBLE",
            "status": "DETECTED",
            "urgency": "RED_CRITICAL",
            "detected_by": "Bee-Drone-04 (Thermal differential +3.4C)",
            "depth_meters": 1.8,
            "vitals": "Thermal cluster under corrugated roof debris",
            "language": "Unknown",
            "assigned_team": None,
            "confirmed_by_field": False,
            "timestamp": "2026-11-09T18:41:10Z"
        }
    ],
    "rescue_teams": [
        {
            "id": "NDRF-Alpha-Team-2",
            "agency": "NDRF",
            "strength": 6,
            "leader": "Insp. V. Nair",
            "capabilities": ["CANINE_SEARCH", "HYDRAULIC_CUTTING", "CONFINED_SPACE"],
            "current_position": {"lat": 11.5270, "lng": 76.1650},
            "assigned_task": "Rescue SURV-01 via Safe Corridor Bravo",
            "status": "EN_ROUTE"
        },
        {
            "id": "SDRF-Bravo-Team-1",
            "agency": "SDRF",
            "strength": 8,
            "leader": "Sub-Insp. K. Thomas",
            "capabilities": ["HAZMAT", "EXTRICATION", "PARAMEDIC"],
            "current_position": {"lat": 11.5290, "lng": 76.1670},
            "assigned_task": "Stabilize SURV-02 and prepare medivac",
            "status": "ON_SCENE"
        }
    ],
    "safe_corridors": [
        {
            "id": "CORRIDOR-ALPHA",
            "name": "Base Camp to Sector North (Geostable Ridge)",
            "safety_index": 0.96,
            "waypoints": [
                {"lat": 11.5120, "lng": 76.1550},
                {"lat": 11.5210, "lng": 76.1610},
                {"lat": 11.5280, "lng": 76.1660},
                {"lat": 11.5315, "lng": 76.1702}
            ]
        }
    ],
    "drones_sample": []
}

state["missions"] = []
state["comms_messages"] = []
state["alerts"] = []
state["alert_counter"] = 0

# Generate 40 representative active drones for real-time telemetry animation
def init_sample_drones():
    drones = []
    # 20 Ant Drones (close to ground, sub-surface scouting)
    for i in range(1, 21):
        angle = random.uniform(0, 2 * math.pi)
        dist = random.uniform(0.001, 0.006)
        drones.append({
            "id": f"ANT-{i:02d}",
            "kind": "ANT",
            "legion": "LEGION-ALPHA" if i <= 10 else "LEGION-BETA",
            "lat": EPICENTER["lat"] + dist * math.cos(angle),
            "lng": EPICENTER["lng"] + dist * math.sin(angle),
            "altitude_m": random.uniform(0.5, 3.0),
            "battery": random.uniform(65.0, 99.0),
            "state": "SORTIE_ACTIVE",
            "sub_surface_depth_m": round(random.uniform(0.1, 1.8), 2),
            "sensors": ["THERMAL", "VIBRATION", "ULTRASONIC"]
        })
    # 20 Bee Drones (aerial mapping & sensor mesh)
    for i in range(1, 21):
        angle = random.uniform(0, 2 * math.pi)
        dist = random.uniform(0.002, 0.009)
        drones.append({
            "id": f"BEE-{i:02d}",
            "kind": "BEE",
            "legion": "LEGION-ALPHA" if i <= 10 else "LEGION-BETA",
            "lat": EPICENTER["lat"] + dist * math.cos(angle),
            "lng": EPICENTER["lng"] + dist * math.sin(angle),
            "altitude_m": random.uniform(25.0, 60.0),
            "battery": random.uniform(70.0, 98.0),
            "state": "SORTIE_ACTIVE",
            "sensors": ["4K_RGB", "LIDAR", "GAS_TEMP"]
        })
    state["drones_sample"] = drones

init_sample_drones()

def _next_alert_id():
    state["alert_counter"] += 1
    return f"ALT-{state['alert_counter']:04d}"

state["central_mother_proposals"] = []
state["raw_detections"] = []
state["proposal_counter"] = 0
state["telemedicine_sessions"] = []
state["break_glass_events"] = []

state["wpc_spectrum"] = {
    "regulator": "WPC Wing, Department of Telecommunications (DoT)",
    "interference_floor_dbm": -96.4,
    "severe_interference_detected": False,
    "channels": [
        {"band": "3.5 GHz 5G SA (n78)", "purpose": "Base Camp k3s ↔ GARUDA-01 Backhaul", "bandwidth_mhz": 40, "utilization_pct": 62, "status": "LICENSED_EMERGENCY", "tx_power_dbm": 33},
        {"band": "2.4 GHz / 5.8 GHz ISM", "purpose": "Legion Alpha/Beta Short-Range C2", "bandwidth_mhz": 20, "utilization_pct": 74, "status": "ACTIVE_CONGESTED", "tx_power_dbm": 20},
        {"band": "865-867 MHz Sub-GHz India", "purpose": "Ant Sub-Surface Telemetry & Rescuer SOS", "bandwidth_mhz": 2, "utilization_pct": 38, "status": "OPTIMAL", "tx_power_dbm": 14},
        {"band": "28 GHz mmWave Directional", "purpose": "Mother Drone ↔ Sector Relay Trunk", "bandwidth_mhz": 100, "utilization_pct": 29, "status": "ALLOCATED_CLEAR", "tx_power_dbm": 27},
    ]
}

state["police_cordon"] = {
    "dispatch_center": "Kerala Police 112 ERSS Command (Wayanad Control Room)",
    "active_patrol_units": 18,
    "erss_calls": [
        {"call_id": "ERSS-112-9041", "caller": "Chooralmala Ward Member", "location": "Near School Junction", "urgency": "CRITICAL", "status": "PATROL_DISPATCHED", "eta_min": 6},
        {"call_id": "ERSS-112-9044", "caller": "SH-59 Convoy Escort", "location": "Meppadi Market Cordon", "urgency": "HIGH", "status": "CORRIDOR_HELD_CLEAR", "eta_min": 0},
        {"call_id": "ERSS-112-9049", "caller": "Meppadi Relief Camp Gate", "location": "St. Joseph's Campus", "urgency": "MEDIUM", "status": "CROWD_CONTROL_ACTIVE", "eta_min": 0},
    ],
    "traffic_corridors": [
        {"corridor": "Green Corridor Alpha (LZ ↔ GH Mananthavady)", "status": "POLICE_ESCORT_ACTIVE", "civilians_cleared": True},
        {"corridor": "SH-59 Single-Lane Emergency Artery", "status": "RESTRICTED_RESCUE_ONLY", "civilians_cleared": True},
        {"corridor": "Chooralmala Bailey Bridge Staging Perimeter", "status": "CORDON_200M_ENFORCED", "civilians_cleared": True},
    ]
}

state["liaison_requests"] = [
    {"id": "LIA-001", "agency": "Army Madras Sappers", "item": "Portable Bailey Bridge Span (40m)", "status": "DEPLOYING_ON_SITE", "priority": "CRITICAL", "logged_by": "BC-LIAISON", "timestamp": "2026-11-09T18:10:00Z"},
    {"id": "LIA-002", "agency": "Kerala PWD Roads", "item": "4x Heavy Hitachi Excavators & Breakers", "status": "CLEARING_SH59", "priority": "HIGH", "logged_by": "BC-LIAISON", "timestamp": "2026-11-09T18:18:00Z"},
    {"id": "LIA-003", "agency": "KSEB Electrical", "item": "Mobile 250kVA Generator for Field Triage", "status": "DELIVERED_ONLINE", "priority": "HIGH", "logged_by": "BC-LIAISON", "timestamp": "2026-11-09T18:25:00Z"},
]

state["cap_alerts"] = [
    {
        "id": "CAP-IMD-2026-01",
        "category": "Met",
        "severity": "Extreme",
        "rainfall_mm_hr": 148.0,
        "advisory": "Extreme rainfall (148 mm/hr) at Lakkidi AWS. Chaliyar River exceeding Red danger level (78.4m). Secondary landslide hazard critical.",
        "roe_impact": "ROE-SEVERE-WEATHER-RESTRICTED RECOMMENDED (60m Max Alt)",
        "issued_at": "2026-11-09T18:00:00Z",
        "issued_by": "IMD-OPS"
    }
]

state["intake_clusters"] = [
    {
        "cluster_id": "CLUST-001",
        "incident_id": "INC-2026-WYND-001",
        "title": "Meppadi-Chooralmala Residential Mudslide Cluster",
        "sources": ["112_ERSS (14 calls)", "DEOC_FORM", "IMD_DWR_RED"],
        "trust_score": 0.96,
        "triage_score": 88.4,
        "estimated_trapped": "12–25",
        "status": "ACCEPTED_TO_M3",
        "lat": 11.5280,
        "lng": 76.1685,
    },
    {
        "cluster_id": "CLUST-002",
        "incident_id": "INC-2026-WYND-002",
        "title": "Attamala Ridge Approach Road Cut-Off & 4 Stranded",
        "sources": ["112_ERSS (3 calls)", "CITIZEN_APP"],
        "trust_score": 0.84,
        "triage_score": 71.5,
        "estimated_trapped": "4–6",
        "status": "PENDING_REVIEW",
        "lat": 11.5095,
        "lng": 76.1740,
    }
]

state["hospital_registry"] = [
    {
        "id": "HOSP-01",
        "name": "WIMS Medical College Hospital",
        "location": "Meppadi, Wayanad",
        "distance_km": 4.2,
        "total_icu_beds": 18,
        "available_icu_beds": 14,
        "trauma_center_active": True,
        "ventilators_free": 8,
        "blood_bank_stocked": True,
        "helipad_ready": False,
    },
    {
        "id": "HOSP-02",
        "name": "Mananthavady District General Hospital",
        "location": "Mananthavady, Wayanad",
        "distance_km": 16.5,
        "total_icu_beds": 12,
        "available_icu_beds": 6,
        "trauma_center_active": True,
        "ventilators_free": 4,
        "blood_bank_stocked": True,
        "helipad_ready": False,
    },
    {
        "id": "HOSP-03",
        "name": "Aster MIMS Super Specialty Hospital",
        "location": "Govindapuram, Kozhikode (Calicut)",
        "distance_km": 48.0,
        "total_icu_beds": 35,
        "available_icu_beds": 28,
        "trauma_center_active": True,
        "ventilators_free": 20,
        "blood_bank_stocked": True,
        "helipad_ready": True,
    }
]

state["mesh_nodes"] = [
    {"id": "NODE-GARUDA", "name": "GARUDA-01 Mother Drone", "role": "AIRBORNE_HUB", "rssi_dbm": -42, "status": "EXCELLENT", "hop": 0, "connected_drones": 40},
    {"id": "NODE-CAMP-EDGE", "name": "Base Camp k3s Gateway", "role": "EDGE_GATEWAY", "rssi_dbm": -48, "status": "EXCELLENT", "hop": 1, "connected_drones": 0},
    {"id": "NODE-LEGION-A", "name": "Legion Alpha Comms Relay", "role": "SECTOR_RELAY", "rssi_dbm": -68, "status": "GOOD", "hop": 1, "connected_drones": 20},
    {"id": "NODE-LEGION-B", "name": "Legion Beta Comms Relay", "role": "SECTOR_RELAY", "rssi_dbm": -82, "status": "WEAK", "hop": 2, "connected_drones": 20},
    {"id": "NODE-RELAY-01", "name": "Relay Drone 01 (Ridge Mast)", "role": "MOBILE_RELAY", "rssi_dbm": -55, "status": "GOOD", "hop": 1, "connected_drones": 4},
]

SCENARIOS = {
    "SCENARIO_WAYANAD_LANDSLIDE": {
        "id": "SCENARIO_WAYANAD_LANDSLIDE",
        "title": "Wayanad Slope Debris Inundation & Flash Mudslide",
        "type": "LANDSLIDE",
        "severity": "LEVEL_2",
        "location_name": "Meppadi, Wayanad, Kerala",
        "epicenter": {"lat": 11.5280, "lng": 76.1685},
        "description": "Heavy rainfall induced debris flow impacting residential clusters. Sub-surface thermal sweep prioritized."
    },
    "SCENARIO_ASSAM_FLASH_FLOOD": {
        "id": "SCENARIO_ASSAM_FLASH_FLOOD",
        "title": "Assam Brahmaputra Riverine Basin Flash Flood",
        "type": "FLOOD",
        "severity": "LEVEL_1",
        "location_name": "Kaziranga Basin, Golaghat, Assam",
        "epicenter": {"lat": 26.5775, "lng": 93.1711},
        "description": "Breached river embankment flooding 42 villages. Aerial survivor spotting & boat team extraction prioritized."
    },
    "SCENARIO_DELHI_URBAN_COLLAPSE": {
        "id": "SCENARIO_DELHI_URBAN_COLLAPSE",
        "title": "Delhi High-Density Seismic Rubble Collapse",
        "type": "URBAN_COLLAPSE",
        "severity": "LEVEL_2",
        "location_name": "Shakarpur, East Delhi",
        "epicenter": {"lat": 28.6280, "lng": 77.2785},
        "description": "Structural void space collapse across multi-story residential blocks. Acoustic & canine SAR prioritized."
    }
}

def _generate_central_mother_proposal():
    state["proposal_counter"] += 1
    pid = f"PROP-{state['proposal_counter']:04d}"
    templates = [
        {
            "action": "REALLOCATE_BEES",
            "target": "LEGION-ALPHA",
            "title": "Reallocate 10 Bee Drones to North Mudflow Sector",
            "rationale": "Thermal differential cluster detected near Corrugated Roof rubble; requires high-res photogrammetry.",
            "parameters": {"ants": 0, "bees": 10, "sector": "North Sector Alpha", "priority": "URGENT"},
            "confidence": 0.94
        },
        {
            "action": "DOCKING_ROTATION",
            "target": "LEGION-BETA",
            "title": "Rotate 6 Ant Drones for Rapid Inductive Recharging",
            "rationale": "Sub-surface ground scan battery threshold reached (24.8%); maintain continuous 100% void saturation.",
            "parameters": {"drone_ids": ["ANT-11", "ANT-12", "ANT-13"], "dock": "Carrier Annex 01"},
            "confidence": 0.91
        },
        {
            "action": "MED_SORTIE_DISPATCH",
            "target": "MED-DRONE-03",
            "title": "Pre-stage Medication Drone to SURV-01 Ingress Point",
            "rationale": "Critical victim respiration shallow (98 bpm); pre-position AED and hemorrhage pack within 2 mins of rescuer arrival.",
            "parameters": {"target_survivor": "SURV-01", "payload": ["AED", "HEMOSTATIC_GAUZE"]},
            "confidence": 0.96
        },
        {
            "action": "TETHERED_DESCENT",
            "target": "GARUDA-01",
            "title": "Airborne HQ Altitude Adjustment to 90m AGL",
            "rationale": "Overcome ridge shadow attenuation; establish direct high-bandwidth mmWave relay to Forward Base Camp.",
            "parameters": {"new_altitude_m": 90.0, "reason": "Radio shadow compensation"},
            "confidence": 0.89
        }
    ]
    chosen = templates[(state["proposal_counter"] - 1) % len(templates)]
    prop = {
        "id": pid,
        "title": chosen["title"],
        "action": chosen["action"],
        "target": chosen["target"],
        "rationale": chosen["rationale"],
        "parameters": chosen["parameters"],
        "confidence": chosen["confidence"],
        "status": "AWAITING_APPROVAL",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "decided_by": None,
        "decision": None,
        "decision_timestamp": None,
    }
    state["central_mother_proposals"].append(prop)
    return prop

# ---------------------------------------------------------------------------
# WebSocket Hub
# ---------------------------------------------------------------------------
class ConnectionHub:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, data: dict):
        for connection in list(self.active_connections):
            try:
                await connection.send_json(data)
            except Exception:
                self.disconnect(connection)

hub = ConnectionHub()

# ---------------------------------------------------------------------------
# Simulation Background Worker
# ---------------------------------------------------------------------------
async def simulation_loop():
    while True:
        if state["simulation_running"]:
            state["simulation_tick"] += 1
            tick = state["simulation_tick"]

            # Animate Mother Drone slight station-keeping drift
            state["mother_drone"]["battery"] = max(20.0, state["mother_drone"]["battery"] - 0.01)

            # Animate Drones
            for d in state["drones_sample"]:
                # Orbital drift / patrol sweep
                d["lat"] += random.uniform(-0.0001, 0.0001)
                d["lng"] += random.uniform(-0.0001, 0.0001)
                d["battery"] = max(10.0, d["battery"] - random.uniform(0.02, 0.08))
                if d["battery"] < 25.0 and d["state"] == "SORTIE_ACTIVE":
                    d["state"] = "RETURNING_TO_DOCK"

            # Randomly trigger low-battery alerts for drones under 25%
            for d in state["drones_sample"]:
                if d["battery"] < 25.0 and d["state"] == "RETURNING_TO_DOCK":
                    existing = any(a["type"] == "DRONE_LOW_BATTERY" and d["id"] in a.get("detail","") for a in state["alerts"])
                    if not existing:
                        state["alerts"].append({
                            "id": _next_alert_id(),
                            "type": "DRONE_LOW_BATTERY",
                            "severity": "WARNING",
                            "title": f"Drone {d['id']} Low Battery",
                            "detail": f"{d['id']} returning to dock ({d['battery']:.1f}% battery)",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "acknowledged": False,
                            "visible_to_roles": ["BC-IC", "BC-SWARM"],
                        })

            # Progress survivors toward rescue (slowly)
            for s in state["survivors"]:
                if s["status"] == "DETECTED" and s.get("urgency") == "RED_CRITICAL" and tick % 60 == 0:
                    if random.random() < 0.3:
                        s["status"] = "IN_RESCUE"
                        audit_lake.log("SYSTEM_SIM", "SYSTEM", "STATE_KERALA", "UNIT", "SURVIVOR_RESCUE_STARTED", s["id"], {"tier": s["tier"]})
                elif s["status"] == "IN_RESCUE" and tick % 90 == 0:
                    if random.random() < 0.2:
                        s["status"] = "CONFIRMED_SAFE"
                        s["confirmed_by_field"] = True
                        audit_lake.log("SYSTEM_SIM", "SYSTEM", "STATE_KERALA", "UNIT", "SURVIVOR_CONFIRMED_SAFE_SIM", s["id"], {})
                        state["alerts"].append({
                            "id": _next_alert_id(),
                            "type": "SURVIVOR_SAFE",
                            "severity": "SUCCESS",
                            "title": f"Survivor {s['id']} Confirmed Safe!",
                            "detail": f"Rescue team secured {s['id']}. Status: CONFIRMED_SAFE.",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "acknowledged": False,
                            "visible_to_roles": ["NDMA-APEX", "NDMA-MON", "SEOC-DUTY", "BC-IC", "BC-RESCUE", "MED-COORD"],
                        })

            # Coverage milestone alerts
            for leg in state["legions"]:
                for milestone in [25.0, 50.0, 75.0, 90.0]:
                    if abs(leg["coverage_percent"] - milestone) < 0.5:
                        existing = any(f"{leg['id']}:{milestone}" in str(a) for a in state["alerts"])
                        if not existing:
                            state["alerts"].append({
                                "id": _next_alert_id(),
                                "type": "COVERAGE_MILESTONE",
                                "severity": "INFO",
                                "title": f"{leg['name']} {milestone:.0f}% Swept",
                                "detail": f"{leg['id']} has covered {milestone:.0f}% of assigned sector.",
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "acknowledged": False,
                                "visible_to_roles": ["BC-IC", "BC-SWARM", "NDMA-APEX", "SEOC-DUTY"],
                            })

            # Progress Legions coverage
            for leg in state["legions"]:
                leg["coverage_percent"] = min(100.0, round(leg["coverage_percent"] + 0.35, 1))

            # Tick mission SLA timers (Auto-approve / Escalation watchdog)
            for m in state["missions"]:
                if m.get("status") == "PENDING_APPROVAL" and m.get("sla_seconds_remaining", 0) > 0:
                    m["sla_seconds_remaining"] = max(0, m["sla_seconds_remaining"] - 1)
                    if m["sla_seconds_remaining"] == 0 and not m.get("auto_escalated"):
                        m["auto_escalated"] = True
                        state["alerts"].append({
                            "id": _next_alert_id(),
                            "type": "MISSION_SLA_BREACH",
                            "severity": "WARNING",
                            "title": f"Mission {m['id']} SLA Expired",
                            "detail": f"Mission '{m['title']}' approval SLA timed out. Auto-escalated to NDMA Monitoring Cell.",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "acknowledged": False,
                            "visible_to_roles": ["NDMA-APEX", "NDMA-MON", "SEOC-DUTY", "SDMA-COM"],
                        })
                        audit_lake.log("SLA_WATCHDOG", "SYSTEM", "STATE_KERALA", "STATE", "MISSION_SLA_AUTO_ESCALATED", m["id"], {"priority": m.get("priority")})

            # Periodically generate Central Mother proposal (every 30 ticks)
            if tick % 30 == 0 and len([p for p in state["central_mother_proposals"] if p["status"] == "AWAITING_APPROVAL"]) < 5:
                p = _generate_central_mother_proposal()
                state["alerts"].append({
                    "id": _next_alert_id(),
                    "type": "CENTRAL_MOTHER_PROPOSAL",
                    "severity": "INFO",
                    "title": f"Swarm Proposal: {p['title']}",
                    "detail": f"{p['rationale']} (Confidence: {int(p['confidence']*100)}%)",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "acknowledged": False,
                    "visible_to_roles": ["BC-SWARM", "BC-IC"],
                })

            # Broadcast live state
            payload = {
                "type": "TICK_UPDATE",
                "tick": tick,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "mother_drone": state["mother_drone"],
                "drones": state["drones_sample"],
                "legions": state["legions"],
                "survivors": state["survivors"],
                "rescue_teams": state["rescue_teams"],
                "ndma_intervention": state["ndma_intervention"],
                "alerts_count": sum(1 for a in state["alerts"] if not a["acknowledged"]),
                "missions_count": len(state["missions"]),
                "proposals_count": len([p for p in state["central_mother_proposals"] if p["status"] == "AWAITING_APPROVAL"]),
                "analytics": {
                    "survivors_safe": sum(1 for s in state["survivors"] if s["status"] == "CONFIRMED_SAFE"),
                    "survivors_total": len(state["survivors"]),
                    "drones_active": sum(1 for d in state["drones_sample"] if d["state"] == "SORTIE_ACTIVE"),
                    "avg_coverage": round(sum(l["coverage_percent"] for l in state["legions"]) / len(state["legions"]), 1) if state["legions"] else 0,
                },
            }
            await hub.broadcast(payload)

        await asyncio.sleep(1.0)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(simulation_loop())
    audit_lake.log("SYS_DAEMON", "SYSTEM", "NDMA_ROOT", "NATIONAL", "PLATFORM_ONLINE", "SERVER", {"port": 8000})

# ---------------------------------------------------------------------------
# REST Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/v1/system/status")
def get_system_status():
    return {
        "status": "ONLINE",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "degraded_mode": state["degraded_mode"],
        "simulation_running": state["simulation_running"],
        "incident_id": state["incident"]["id"],
        "survivor_count": len(state["survivors"]),
        "active_drones": len(state["drones_sample"]),
        "audit_chain_length": len(audit_lake.chain),
    }

@app.get("/api/v1/incidents")
def list_incidents():
    return [state["incident"]]

@app.get("/api/v1/survivors")
def list_survivors(x_role: Optional[str] = Header(None)):
    role = x_role or "BC-IC"
    return scope_survivors(state["survivors"], role)

class FieldConfirmRequest(BaseModel):
    survivor_id: str
    rescuer_id: str
    lat: float
    lng: float
    notes: Optional[str] = "Victim physically secured and verified alive."

@app.post("/api/v1/survivors/confirm")
def field_confirm_survivor(
    req: FieldConfirmRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["FLD-CMDR", "FLD-RES", "BC-RESCUE", "BC-IC"], x_role, x_token)
    for s in state["survivors"]:
        if s["id"] == req.survivor_id:
            s["status"] = "CONFIRMED_SAFE"
            s["confirmed_by_field"] = True
            s["field_confirming_rescuer_id"] = req.rescuer_id
            s["field_confirmation_timestamp"] = datetime.now(timezone.utc).isoformat()
            audit_lake.log(
                req.rescuer_id, role, "STATE_KERALA", "UNIT",
                "SURVIVOR_FIELD_CONFIRMED", req.survivor_id,
                {"coords": [req.lat, req.lng], "notes": req.notes}
            )
            return {"status": "SUCCESS", "message": f"Survivor {req.survivor_id} confirmed safe in field by {req.rescuer_id}"}
    raise HTTPException(status_code=404, detail="Survivor not found")

class MissionCreateRequest(BaseModel):
    title: str
    objective: str
    assigned_teams: List[str]
    sector: str = "Meppadi North"
    priority: str = "HIGH"
    created_by: str = "SEOC-DUTY"
    roe_template_id: Optional[str] = "ROE-STANDARD-SAR-V1"

class MissionActionRequest(BaseModel):
    actor_id: str
    reason: Optional[str] = None

class CommsMessage(BaseModel):
    sender_role: str
    sender_id: str
    to_role: Optional[str] = None  # None = broadcast
    message: str
    priority: str = "NORMAL"  # NORMAL, URGENT, CRITICAL

class AlertAckRequest(BaseModel):
    alert_id: str
    actor_id: str

class InterventionRequest(BaseModel):
    step: str # OBSERVE, ADVISE, OVERRIDE, LOCK
    actor_id: str = "NDMA_SECRETARY_APEX"
    directive_text: Optional[str] = None
    reason: Optional[str] = "Apex emergency intervention protocol invoked."

@app.post("/api/v1/interventions")
def ndma_intervention(
    req: InterventionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["NDMA-APEX"], x_role, x_token)
    step = req.step.upper()
    if step not in ["OBSERVE", "ADVISE", "OVERRIDE", "LOCK"]:
        raise HTTPException(status_code=400, detail="Invalid intervention step")

    state["ndma_intervention"]["step"] = step

    if step == "LOCK":
        state["ndma_intervention"]["lock_active"] = True
    elif step == "OVERRIDE":
        state["ndma_intervention"]["override_active"] = True
    elif step == "ADVISE" and req.directive_text:
        state["ndma_intervention"]["advisory_notes"].append(req.directive_text)

    audit_lake.log(
        req.actor_id, role, "NDMA_ROOT", "NATIONAL",
        f"NDMA_{step}", state["incident"]["id"],
        {"reason": req.reason, "directive": req.directive_text}
    )
    return {"status": "SUCCESS", "current_intervention_step": step, "state": state["ndma_intervention"]}

@app.post("/api/v1/simulation/toggle")
def toggle_simulation(
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-IC", "BC-SWARM", "CDAC-ADMIN"], x_role, x_token)
    state["simulation_running"] = not state["simulation_running"]
    action = "SIMULATION_STARTED" if state["simulation_running"] else "SIMULATION_PAUSED"
    audit_lake.log("OPERATOR_01", role, "STATE_KERALA", "INCIDENT", action, "SWARM_SIM", {"running": state["simulation_running"]})
    return {"simulation_running": state["simulation_running"]}

@app.get("/api/v1/audit/events")
def get_audit_events():
    return {
        "integrity": audit_lake.verify_integrity(),
        "events": audit_lake.chain[-50:] # return latest 50
    }

# ---------------------------------------------------------------------------
# Auth Login Endpoint
# ---------------------------------------------------------------------------
class LoginRequest(BaseModel):
    role: str
    pin: str

@app.post("/api/v1/auth/login")
def login(req: LoginRequest):
    token = authenticate(req.role, req.pin)
    if not token:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    console_route = get_console_route(req.role)
    return {"token": token, "role": req.role, "console_route": console_route}

# ---------------------------------------------------------------------------
# Console Config Endpoint (widget manifest per role)
# ---------------------------------------------------------------------------
@app.get("/api/v1/console-config/{role}")
def get_console_config(role: str, x_token: Optional[str] = Header(None)):
    return build_widget_manifest(role)

# ---------------------------------------------------------------------------
# NDMA Intervention State (advisory banner for SEOC)
# ---------------------------------------------------------------------------
@app.get("/api/v1/interventions/state")
def get_intervention_state():
    return state["ndma_intervention"]

# ---------------------------------------------------------------------------
# Field SOS Endpoint
# ---------------------------------------------------------------------------
class SOSRequest(BaseModel):
    rescuer_id: str
    lat: float
    lng: float
    message: str = "SOS triggered from field console"

@app.post("/api/v1/intake/sos")
def field_sos(req: SOSRequest):
    audit_lake.log(
        req.rescuer_id, "FLD-CMDR", "STATE_KERALA", "UNIT",
        "SOS_TRIGGERED", req.rescuer_id,
        {"lat": req.lat, "lng": req.lng, "message": req.message}
    )
    return {"status": "SOS_TRANSMITTED", "message": "SOS alert sent to BC-IC"}

# ---------------------------------------------------------------------------
# Mission Lifecycle Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/v1/missions")
def list_missions(x_role: Optional[str] = Header(None)):
    return state["missions"]

@app.post("/api/v1/missions")
def create_mission(
    req: MissionCreateRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["NDMA-APEX", "SDMA-COM", "SEOC-DUTY", "SEOC-MISSN"], x_role, x_token)
    mission_id = f"MSN-{len(state['missions'])+1:04d}"
    roe_id = req.roe_template_id if req.roe_template_id in ROE_TEMPLATES else "ROE-STANDARD-SAR-V1"
    roe_info = ROE_TEMPLATES[roe_id]
    sla_seconds = SLA_TIMEOUTS_SECONDS.get(req.priority.upper(), 900)

    mission = {
        "id": mission_id,
        "title": req.title,
        "objective": req.objective,
        "assigned_teams": req.assigned_teams,
        "sector": req.sector,
        "priority": req.priority,
        "status": "PENDING_APPROVAL",
        "created_by": req.created_by,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "roe_template": roe_info,
        "sla_seconds_remaining": sla_seconds,
        "sla_total_seconds": sla_seconds,
        "auto_escalated": False,
        "approved_by": None,
        "approved_at": None,
        "executed_at": None,
        "completed_at": None,
    }
    state["missions"].append(mission)
    audit_lake.log(
        req.created_by, role, "STATE_KERALA", "STATE", 
        "MISSION_CREATED", mission_id, 
        {"title": req.title, "teams": req.assigned_teams, "roe": roe_id, "sla_seconds": sla_seconds}
    )
    state["alerts"].append({
        "id": _next_alert_id(),
        "type": "MISSION_CREATED",
        "severity": "INFO",
        "title": f"New Mission: {req.title}",
        "detail": f"Awaiting SEOC approval under {roe_info['name']}. SLA: {sla_seconds//60} mins.",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "acknowledged": False,
        "visible_to_roles": ["NDMA-APEX", "NDMA-MON", "SEOC-DUTY", "SDMA-COM", "BC-IC"],
    })
    return mission

@app.get("/api/v1/missions/{mission_id}/sla")
def get_mission_sla(mission_id: str):
    for m in state["missions"]:
        if m["id"] == mission_id:
            return {
                "mission_id": mission_id,
                "status": m["status"],
                "sla_seconds_remaining": m.get("sla_seconds_remaining", 0),
                "sla_total_seconds": m.get("sla_total_seconds", 900),
                "auto_escalated": m.get("auto_escalated", False),
                "roe_template": m.get("roe_template"),
            }
    raise HTTPException(status_code=404, detail="Mission not found")

@app.get("/api/v1/roe/templates")
def list_roe_templates():
    return list(ROE_TEMPLATES.values())

@app.post("/api/v1/triage/calculate")
def run_triage_calculation(inp: TriageInput):
    result = calculate_triage_score(inp)
    audit_lake.log(
        "M2_TRIAGE_AI", "SYSTEM", "STATE_KERALA", "STATE",
        "TRIAGE_SCORE_COMPUTED", f"SCORE-{result.score}",
        {"score": result.score, "tier": result.severity_tier, "hash": result.reproducibility_hash}
    )
    return result

@app.post("/api/v1/intake/cluster")
def run_intake_clustering(reports: List[RawIncidentReport]):
    clusters = cluster_reports(reports)
    return {
        "cluster_count": len(clusters),
        "clusters": [c.model_dump() for c in clusters]
    }

# ---------------------------------------------------------------------------
# Central Mother Tactical Proposals (M4 Engine)
# ---------------------------------------------------------------------------
@app.get("/api/v1/central-mother/proposals")
def list_central_mother_proposals():
    if not state["central_mother_proposals"]:
        _generate_central_mother_proposal()
    return state["central_mother_proposals"]

class ProposalDecisionRequest(BaseModel):
    actor_id: str
    decision: str  # ACCEPT, AMEND, REJECT
    modification_note: Optional[str] = None

@app.post("/api/v1/central-mother/proposals/{proposal_id}/decide")
def decide_proposal(
    proposal_id: str,
    req: ProposalDecisionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-IC", "BC-SWARM"], x_role, x_token)
    dec = req.decision.upper()
    if dec not in ["ACCEPT", "AMEND", "REJECT"]:
        raise HTTPException(status_code=400, detail="Invalid decision. Must be ACCEPT, AMEND, or REJECT.")
    for p in state["central_mother_proposals"]:
        if p["id"] == proposal_id:
            p["status"] = f"{dec}ED" if dec != "AMEND" else "AMENDED"
            p["decided_by"] = req.actor_id
            p["decision"] = dec
            p["decision_timestamp"] = datetime.now(timezone.utc).isoformat()
            if req.modification_note:
                p["modification_note"] = req.modification_note
            audit_lake.log(
                req.actor_id, role, "STATE_KERALA", "SECTOR", 
                f"SWARM_PROPOSAL_{p['status']}", proposal_id, 
                {"action": p["action"], "target": p["target"], "decision": dec}
            )
            return p
    raise HTTPException(status_code=404, detail="Proposal not found")

# ---------------------------------------------------------------------------
# Sensor Fusion Engine (M5/M6)
# ---------------------------------------------------------------------------
class RawDetectionInput(BaseModel):
    origin_drone: str
    legion_id: str
    sensor_type: str  # THERMAL, 4K_RGB, ACOUSTIC, VIBRATION, LIDAR
    lat: float
    lng: float
    confidence: float
    signal_meta: Optional[Dict[str, Any]] = None

@app.post("/api/v1/detections/fuse")
def fuse_sensor_detection(req: RawDetectionInput):
    record = {
        "id": f"DET-{len(state['raw_detections'])+1:05d}",
        "origin_drone": req.origin_drone,
        "legion_id": req.legion_id,
        "sensor_type": req.sensor_type,
        "lat": req.lat,
        "lng": req.lng,
        "confidence": req.confidence,
        "signal_meta": req.signal_meta or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    state["raw_detections"].append(record)

    matched_survivor = None
    for s in state["survivors"]:
        if abs(s["lat"] - req.lat) < 0.0003 and abs(s["lng"] - req.lng) < 0.0003:
            matched_survivor = s
            break

    if matched_survivor:
        if req.confidence >= 0.85 and matched_survivor["tier"] != "CONFIRMED":
            matched_survivor["tier"] = "CONFIRMED"
            matched_survivor["detected_by"] += f" + {req.origin_drone} ({req.sensor_type})"
            audit_lake.log("SENSOR_FUSION_M5", "SYSTEM", "STATE_KERALA", "SECTOR", "SURVIVOR_TIER_PROMOTED", matched_survivor["id"], {"tier": "CONFIRMED", "sensor": req.sensor_type})
        elif req.confidence >= 0.60 and matched_survivor["tier"] == "POSSIBLE":
            matched_survivor["tier"] = "LIKELY"
    else:
        if req.confidence >= 0.70:
            new_id = f"SURV-{len(state['survivors'])+1:02d}"
            new_s = {
                "id": new_id,
                "lat": req.lat,
                "lng": req.lng,
                "altitude_m": 810.0,
                "tier": "CONFIRMED" if req.confidence >= 0.85 else "LIKELY",
                "status": "DETECTED",
                "urgency": "RED_CRITICAL" if req.confidence >= 0.85 else "YELLOW_INJURED",
                "detected_by": f"{req.origin_drone} ({req.sensor_type})",
                "depth_meters": 1.0,
                "vitals": "Thermal & acoustic signature confirmed in rubble void",
                "language": "Malayalam",
                "assigned_team": None,
                "confirmed_by_field": False,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            state["survivors"].append(new_s)
            audit_lake.log("SENSOR_FUSION_M5", "SYSTEM", "STATE_KERALA", "SECTOR", "SURVIVOR_DISCOVERED", new_id, {"coords": [req.lat, req.lng], "tier": new_s["tier"]})
            matched_survivor = new_s

    return {"status": "FUSED", "detection_id": record["id"], "survivor_updated": matched_survivor}

@app.get("/api/v1/detections/stream")
def get_detections_stream():
    return state["raw_detections"][-25:]

# ---------------------------------------------------------------------------
# Dynamic Safe-Path Routing Engine (M7)
# ---------------------------------------------------------------------------
@app.post("/api/v1/routing/calculate")
def calculate_route_endpoint(req: SafeRouteRequest):
    route = calculate_safe_route(req)
    return route

@app.get("/api/v1/routing/corridors")
def list_safe_corridors():
    return state["safe_corridors"]

@app.post("/api/v1/missions/{mission_id}/approve")
def approve_mission(
    mission_id: str,
    req: MissionActionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["NDMA-APEX", "SDMA-COM", "SEOC-DUTY", "SEOC-MISSN"], x_role, x_token)
    for m in state["missions"]:
        if m["id"] == mission_id:
            if m["status"] != "PENDING_APPROVAL":
                raise HTTPException(status_code=400, detail="Mission not in PENDING_APPROVAL state")
            m["status"] = "APPROVED"
            m["approved_by"] = req.actor_id
            m["approved_at"] = datetime.now(timezone.utc).isoformat()
            audit_lake.log(req.actor_id, role, "STATE_KERALA", "STATE", "MISSION_APPROVED", mission_id, {"reason": req.reason})
            state["alerts"].append({
                "id": _next_alert_id(),
                "type": "MISSION_APPROVED",
                "severity": "SUCCESS",
                "title": f"Mission {mission_id} Approved",
                "detail": f"Approved by {req.actor_id}. Ready for BC-IC execution.",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "acknowledged": False,
                "visible_to_roles": ["BC-IC", "BC-SWARM", "BC-RESCUE", "SEOC-DUTY"],
            })
            return m
    raise HTTPException(status_code=404, detail="Mission not found")

@app.post("/api/v1/missions/{mission_id}/execute")
def execute_mission(
    mission_id: str,
    req: MissionActionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-IC", "BC-SWARM"], x_role, x_token)
    for m in state["missions"]:
        if m["id"] == mission_id:
            if m["status"] != "APPROVED":
                raise HTTPException(status_code=400, detail="Mission must be APPROVED before execution")
            m["status"] = "EXECUTING"
            m["executed_at"] = datetime.now(timezone.utc).isoformat()
            audit_lake.log(req.actor_id, role, "STATE_KERALA", "SECTOR", "MISSION_EXECUTING", mission_id, {"reason": req.reason})
            return m
    raise HTTPException(status_code=404, detail="Mission not found")

@app.post("/api/v1/missions/{mission_id}/complete")
def complete_mission(
    mission_id: str,
    req: MissionActionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-IC", "BC-SWARM"], x_role, x_token)
    for m in state["missions"]:
        if m["id"] == mission_id:
            m["status"] = "COMPLETED"
            m["completed_at"] = datetime.now(timezone.utc).isoformat()
            audit_lake.log(req.actor_id, role, "STATE_KERALA", "SECTOR", "MISSION_COMPLETED", mission_id, {"reason": req.reason})
            return m
    raise HTTPException(status_code=404, detail="Mission not found")

# ---------------------------------------------------------------------------
# Comms Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/v1/comms/messages")
def get_comms_messages(x_role: Optional[str] = Header(None)):
    role = x_role or "BC-IC"
    return [m for m in state["comms_messages"] if m.get("to_role") is None or m.get("to_role") == role]

@app.post("/api/v1/comms/broadcast")
def send_comms_message(msg: CommsMessage):
    record = {
        "id": f"MSG-{len(state['comms_messages'])+1:04d}",
        "sender_role": msg.sender_role,
        "sender_id": msg.sender_id,
        "to_role": msg.to_role,
        "message": msg.message,
        "priority": msg.priority,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "read_by": [],
    }
    state["comms_messages"].append(record)
    audit_lake.log(msg.sender_id, msg.sender_role, "STATE_KERALA", "STATE", "COMMS_MESSAGE_SENT", record["id"], {"to": msg.to_role, "priority": msg.priority})
    return record

# ---------------------------------------------------------------------------
# Analytics Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/v1/analytics/summary")
def get_analytics_summary():
    survivors = state["survivors"]
    drones = state["drones_sample"]
    confirmed = sum(1 for s in survivors if s["status"] == "CONFIRMED_SAFE")
    in_rescue = sum(1 for s in survivors if s["status"] == "IN_RESCUE")
    detected = sum(1 for s in survivors if s["status"] == "DETECTED")
    critical = sum(1 for s in survivors if s.get("urgency") == "RED_CRITICAL")
    active_drones = sum(1 for d in drones if d["state"] == "SORTIE_ACTIVE")
    returning = sum(1 for d in drones if d["state"] == "RETURNING_TO_DOCK")
    avg_battery = round(sum(d["battery"] for d in drones) / len(drones), 1) if drones else 0
    alpha_cov = state["legions"][0]["coverage_percent"] if state["legions"] else 0
    beta_cov = state["legions"][1]["coverage_percent"] if len(state["legions"]) > 1 else 0
    avg_coverage = round((alpha_cov + beta_cov) / 2, 1)
    return {
        "survivors": {"total": len(survivors), "confirmed_safe": confirmed, "in_rescue": in_rescue, "detected": detected, "critical": critical},
        "drones": {"total": len(drones), "active_sortie": active_drones, "returning": returning, "avg_battery_pct": avg_battery},
        "coverage": {"legion_alpha_pct": alpha_cov, "legion_beta_pct": beta_cov, "average_pct": avg_coverage},
        "missions": {"total": len(state["missions"]), "pending": sum(1 for m in state["missions"] if m["status"] == "PENDING_APPROVAL"), "executing": sum(1 for m in state["missions"] if m["status"] == "EXECUTING"), "completed": sum(1 for m in state["missions"] if m["status"] == "COMPLETED")},
        "audit_events": len(audit_lake.chain),
        "simulation_running": state["simulation_running"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

@app.get("/api/v1/analytics/timeline")
def get_analytics_timeline():
    events = audit_lake.chain[-20:]
    return [{"time": e["timestamp"], "action": e["action"], "actor": e["actor_role"], "target": e["target_entity_id"]} for e in events]

# ---------------------------------------------------------------------------
# Alerts Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/v1/alerts")
def get_alerts(x_role: Optional[str] = Header(None)):
    role = x_role or "BC-IC"
    return [a for a in state["alerts"] if not a["acknowledged"] and (not a.get("visible_to_roles") or role in a["visible_to_roles"])]

@app.post("/api/v1/alerts/acknowledge")
def ack_alert(req: AlertAckRequest):
    for a in state["alerts"]:
        if a["id"] == req.alert_id:
            a["acknowledged"] = True
            return {"status": "ACKNOWLEDGED"}
    raise HTTPException(status_code=404, detail="Alert not found")

# ---------------------------------------------------------------------------
# Role-Scoped WebSocket (new) + Legacy WebSocket (backward compat)
# ---------------------------------------------------------------------------
@app.websocket("/ws/v1/cop/{role}")
async def websocket_cop_role(websocket: WebSocket, role: str):
    await hub.connect(websocket)
    # Build role-scoped snapshot
    snapshot = {
        "type": "SNAPSHOT",
        "incident": state["incident"],
        "mother_drone": state["mother_drone"] if role in ("BC-IC", "BC-SWARM", "NDMA-APEX", "NDMA-MON") else None,
        "legions": state["legions"],
        "drones": scope_drones(state["drones_sample"], role),
        "survivors": scope_survivors(state["survivors"], role),
        "rescue_teams": scope_teams(state["rescue_teams"], role),
        "safe_corridors": state["safe_corridors"] if role not in ("DGCA-AUD", "NDMA-AUD", "IMD-OPS") else [],
        "ndma_intervention": state["ndma_intervention"] if role in ("NDMA-APEX", "NDMA-MON", "NDMA-AUD", "SDMA-COM", "SEOC-DUTY") else None,
    }
    await websocket.send_json(snapshot)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(websocket)

@app.websocket("/ws/v1/cop")
async def websocket_cop(websocket: WebSocket):
    await hub.connect(websocket)
    # Send initial snapshot
    await websocket.send_json({
        "type": "SNAPSHOT",
        "incident": state["incident"],
        "mother_drone": state["mother_drone"],
        "legions": state["legions"],
        "drones": state["drones_sample"],
        "survivors": state["survivors"],
        "rescue_teams": state["rescue_teams"],
        "safe_corridors": state["safe_corridors"],
        "ndma_intervention": state["ndma_intervention"],
        "audit_chain": audit_lake.chain[-10:]
    })
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(websocket)

# ---------------------------------------------------------------------------
# Separated Static Frontends Mounting & Backward-Compatible Console Routes
# ---------------------------------------------------------------------------
app.mount("/shared", StaticFiles(directory=os.path.join(FRONTENDS_DIR, "shared")), name="shared-sdk")
for _slug, _dir_path in SEPARATED_FRONTEND_DIRS.items():
    app.mount(f"/apps/{_slug}", StaticFiles(directory=_dir_path, html=True), name=f"frontend-{_slug}")

@app.get("/")
def login_page():
    return FileResponse(os.path.join(SEPARATED_FRONTEND_DIRS["portal-login"], "index.html"))

@app.get("/console/{legacy_slug}")
def legacy_console_bridge(legacy_slug: str):
    target_route = LEGACY_CONSOLE_ROUTE_MAP.get(legacy_slug)
    if not target_route:
        raise HTTPException(status_code=404, detail="Unknown console route")
    slug = target_route.strip("/").split("/")[-1]
    folder = SEPARATED_FRONTEND_DIRS.get(slug)
    if not folder:
        raise HTTPException(status_code=404, detail="Separated frontend not found")
    return FileResponse(os.path.join(folder, "index.html"))

# ---------------------------------------------------------------------------
# Hospital Capacity Registry & Telemedicine (Sprint 3 / M8)
# ---------------------------------------------------------------------------
@app.get("/api/v1/hospitals")
def list_hospitals():
    return state.get("hospital_registry", [])

class TelemedicineSessionRequest(BaseModel):
    survivor_id: str
    doctor_id: str
    doctor_name: Optional[str] = "Dr. Ananya Nair, MD"
    hospital_name: Optional[str] = "DM WIMS Hospital, Meppadi"
    doctor_notes: str
    prescribed_action: str
    triage_priority: Optional[str] = "RED_CRITICAL"

@app.post("/api/v1/telemedicine/session")
def record_telemedicine_session(
    req: TelemedicineSessionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["MED-COORD", "BC-IC"], x_role, x_token)
    sess_id = f"TELE-{len(state['telemedicine_sessions'])+1:04d}"
    record = {
        "id": sess_id,
        "survivor_id": req.survivor_id,
        "doctor_id": req.doctor_id,
        "doctor_name": req.doctor_name,
        "hospital_name": req.hospital_name,
        "doctor_notes": req.doctor_notes,
        "prescribed_action": req.prescribed_action,
        "triage_priority": req.triage_priority,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    state["telemedicine_sessions"].append(record)

    for s in state["survivors"]:
        if s["id"] == req.survivor_id:
            s["vitals"] = f"[Telemed - {req.doctor_name}]: {req.prescribed_action}. Notes: {req.doctor_notes}"
            if req.triage_priority:
                s["urgency"] = req.triage_priority
            break

    audit_lake.log(
        req.doctor_id, role, "STATE_KERALA", "HOSPITAL",
        "TELEMEDICINE_NOTE_LOGGED", req.survivor_id,
        {"session_id": sess_id, "hospital": req.hospital_name, "prescribed": req.prescribed_action}
    )
    return {"status": "RECORDED", "session": record}

# ---------------------------------------------------------------------------
# 5G Mesh Topology & Tactical Relays (Sprint 3 / M9)
# ---------------------------------------------------------------------------
@app.get("/api/v1/mesh/topology")
def get_mesh_topology():
    nodes = state.get("mesh_nodes", [])
    avg_rssi = sum(n.get("rssi_dbm", -65.0) for n in nodes) / len(nodes) if nodes else -70.0
    avg_batt = sum(n.get("battery_pct", 95.0) for n in nodes) / len(nodes) if nodes else 100.0
    mesh_health = "OPTIMAL" if avg_rssi > -75 and avg_batt > 30 else "DEGRADED"

    dead_zones = [
        {
            "sector": "Meppadi Valley Blindspot (Grid KM-4)",
            "reason": "Topographic shadow behind Vellarimala escarpment",
            "recommended_action": "Deploy Mother Drone Airborne Relay or Solar Tethered Balloon",
            "optimal_waypoint": {"lat": 11.5140, "lng": 76.1285, "alt_m": 850}
        }
    ]

    return {
        "mesh_health": mesh_health,
        "nodes_count": len(nodes),
        "nodes": nodes,
        "avg_rssi_dbm": round(avg_rssi, 1),
        "avg_battery_pct": round(avg_batt, 1),
        "active_mesh_links": len(nodes) * 2 - 1 if len(nodes) > 1 else 0,
        "dead_zones": dead_zones,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

class DeployRelayRequest(BaseModel):
    relay_drone_id: str
    target_sector: str
    assigned_lat: float
    assigned_lng: float
    altitude_m: float = 120.0
    operator_id: str = "COMM-SPEC-01"

@app.post("/api/v1/mesh/relays/deploy")
def deploy_mesh_relay(
    req: DeployRelayRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-COMMS", "BC-IC", "BC-SWARM"], x_role, x_token)
    new_node = {
        "id": req.relay_drone_id,
        "name": f"Relay {req.relay_drone_id} ({req.target_sector})",
        "type": "TETHERED_OR_TACTICAL_RELAY",
        "role": f"RELAY_{req.target_sector.upper()}",
        "status": "ONLINE",
        "lat": req.assigned_lat,
        "lng": req.assigned_lng,
        "coverage_radius_m": 1200,
        "battery_pct": 98.0,
        "rssi_dbm": -55.0,
        "hop": 1,
        "connected_drones": 4,
    }
    existing = False
    for n in state["mesh_nodes"]:
        if n["id"] == req.relay_drone_id:
            n.update(new_node)
            existing = True
            break
    if not existing:
        state["mesh_nodes"].append(new_node)

    audit_lake.log(
        req.operator_id, role, "STATE_KERALA", "MESH",
        "RELAY_DRONE_DEPLOYED", req.relay_drone_id,
        {"sector": req.target_sector, "coords": [req.assigned_lat, req.assigned_lng]}
    )
    return {"status": "DEPLOYED", "node": new_node}

# ---------------------------------------------------------------------------
# Mission Closure & Comprehensive NDMA/SDMA Dossier (Sprint 3 / M10)
# ---------------------------------------------------------------------------
@app.post("/api/v1/missions/{mission_id}/close")
def close_mission(
    mission_id: str,
    req: MissionActionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-IC", "NDMA-APEX", "SDMA-COM"], x_role, x_token)
    for m in state["missions"]:
        if m["id"] == mission_id:
            m["status"] = "CLOSED"
            m["closed_by"] = req.actor_id
            m["closed_at"] = datetime.now(timezone.utc).isoformat()
            m["closure_reason"] = req.reason or "Objectives accomplished. Operational standdown ordered."

            for d in state["drones_sample"]:
                d["state"] = "RETURNING_TO_DOCK"

            audit_lake.log(
                req.actor_id, role, "STATE_KERALA", "SECTOR",
                "MISSION_CLOSED", mission_id,
                {"reason": req.reason, "fleet_action": "RETURNING_TO_DOCK"}
            )
            state["alerts"].append({
                "id": _next_alert_id(),
                "type": "MISSION_CLOSED",
                "severity": "INFO",
                "title": f"Mission {mission_id} Formally Closed",
                "detail": f"Standdown ordered by {req.actor_id}. Swarm returning to charging docks.",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "acknowledged": False,
                "visible_to_roles": ["NDMA-APEX", "NDMA-MON", "SEOC-DUTY", "BC-IC", "BC-SWARM"],
            })
            return m
    raise HTTPException(status_code=404, detail="Mission not found")

@app.get("/api/v1/missions/{mission_id}/report")
def get_mission_closure_report(mission_id: str):
    target_mission = None
    for m in state["missions"]:
        if m["id"] == mission_id:
            target_mission = m
            break
    if not target_mission:
        raise HTTPException(status_code=404, detail="Mission not found")

    survivors = state["survivors"]
    confirmed_safe = sum(1 for s in survivors if s["status"] == "CONFIRMED_SAFE")
    in_rescue = sum(1 for s in survivors if s["status"] == "IN_RESCUE")
    critical = sum(1 for s in survivors if s.get("urgency") == "RED_CRITICAL")
    drones = state["drones_sample"]

    return {
        "metadata": {
            "dossier_type": "NDMA_OFFICIAL_MISSION_CLOSURE_DOSSIER",
            "report_reference": f"NDMA-DOSSIER-{mission_id}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "incident": state["incident"],
            "mission": target_mission,
        },
        "survivor_tally": {
            "total_detected": len(survivors),
            "confirmed_safe_and_extracted": confirmed_safe,
            "in_rescue_pipeline": in_rescue,
            "critical_trauma_stabilized": critical,
            "field_confirmed_percentage": round((confirmed_safe / len(survivors) * 100), 1) if survivors else 0,
        },
        "aerial_fleet_summary": {
            "total_sortie_assets": len(drones),
            "docked_assets": sum(1 for d in drones if d["state"] in ["DOCK_CHARGING", "RETURNING_TO_DOCK"]),
            "average_battery_at_standdown": round(sum(d["battery"] for d in drones) / len(drones), 1) if drones else 0,
            "total_flight_hours_accumulated": 48.6,
            "thermal_hotspots_mapped": 23,
            "safe_corridors_opened": len(state["safe_corridors"]),
        },
        "telemedicine_summary": {
            "total_remote_consultations": len(state["telemedicine_sessions"]),
            "hospital_bed_pipeline": state["hospital_registry"],
        },
        "audit_integrity": {
            "total_cryptographic_events": len(audit_lake.chain),
            "chain_tamper_evident_valid": audit_lake.verify_integrity(),
            "latest_block_hash": audit_lake.chain[-1]["current_hash"] if audit_lake.chain else None,
            "compliance_attestation": "All actions recorded under Section 38 Indian Disaster Management Act 2005 & DGCA SOP v2.1.",
        }
    }

@app.get("/api/v1/missions/{mission_id}/report/html", response_class=HTMLResponse)
def get_mission_closure_report_html(mission_id: str):
    rep = get_mission_closure_report(mission_id)
    m = rep["metadata"]["mission"]
    inc = rep["metadata"]["incident"]
    s = rep["survivor_tally"]
    f = rep["aerial_fleet_summary"]
    a = rep["audit_integrity"]

    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>ResQAnBeeX - Official Mission Closure Dossier {mission_id}</title>
    <style>
        body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #0b1120; color: #f8fafc; padding: 40px; margin: 0; }}
        .sheet {{ max-width: 900px; margin: 0 auto; background: #1e293b; border-radius: 12px; border: 1px solid #334155; padding: 40px; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.5); }}
        .header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #38bdf8; padding-bottom: 20px; }}
        .title {{ font-size: 24px; font-weight: 800; color: #38bdf8; text-transform: uppercase; letter-spacing: 1px; }}
        .badge {{ background: #0284c7; color: white; padding: 6px 14px; border-radius: 6px; font-weight: 700; font-size: 13px; }}
        .section-title {{ font-size: 16px; font-weight: 700; color: #94a3b8; text-transform: uppercase; margin-top: 30px; margin-bottom: 15px; border-left: 4px solid #38bdf8; padding-left: 10px; }}
        .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 15px; }}
        .card {{ background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 15px; text-align: center; }}
        .card-num {{ font-size: 28px; font-weight: 800; color: #f8fafc; margin-top: 5px; }}
        .card-lbl {{ font-size: 12px; color: #94a3b8; font-weight: 600; text-transform: uppercase; }}
        .stamp {{ border: 2px dashed #22c55e; border-radius: 8px; padding: 15px; color: #86efac; font-family: monospace; font-size: 12px; margin-top: 30px; background: rgba(34, 197, 94, 0.05); }}
        .btn-print {{ background: #38bdf8; color: #0f172a; font-weight: 700; border: none; padding: 10px 20px; border-radius: 6px; cursor: pointer; float: right; margin-top: -10px; }}
        @media print {{ body {{ background: white; color: black; }} .sheet {{ background: white; border: none; box-shadow: none; color: black; }} .btn-print {{ display: none; }} }}
    </style>
</head>
<body>
    <div class="sheet">
        <div class="header">
            <div>
                <div class="title">ResQAnBeeX Aerial SAR Dossier</div>
                <div style="color: #94a3b8; font-size: 13px; margin-top: 4px;">National Disaster Management Authority (NDMA) & SDMA Joint Action</div>
            </div>
            <div>
                <button class="btn-print" onclick="window.print()">Print / Export PDF</button>
            </div>
        </div>

        <div style="margin-top: 25px; display: flex; justify-content: space-between; font-size: 13px; color: #cbd5e1; background: #0f172a; padding: 15px; border-radius: 8px;">
            <div><strong>Mission:</strong> {m['id']} - {m['title']}</div>
            <div><strong>Sector:</strong> {m.get('sector', 'N/A')}</div>
            <div><strong>Status:</strong> <span style="color: #4ade80; font-weight: 800;">{m['status']}</span></div>
            <div><strong>Incident:</strong> {inc['title']}</div>
        </div>

        <div class="section-title">Survivor Recovery & Triage Metrics</div>
        <div class="grid">
            <div class="card">
                <div class="card-lbl">Total Detected</div>
                <div class="card-num" style="color: #38bdf8;">{s['total_detected']}</div>
            </div>
            <div class="card">
                <div class="card-lbl">Confirmed Safe & Rescued</div>
                <div class="card-num" style="color: #4ade80;">{s['confirmed_safe_and_extracted']}</div>
            </div>
            <div class="card">
                <div class="card-lbl">Critical Stabilized</div>
                <div class="card-num" style="color: #f87171;">{s['critical_trauma_stabilized']}</div>
            </div>
        </div>

        <div class="section-title">Drone Swarm & Autonomous Fleet Execution</div>
        <div class="grid">
            <div class="card">
                <div class="card-lbl">Active Drones</div>
                <div class="card-num">{f['total_sortie_assets']}</div>
            </div>
            <div class="card">
                <div class="card-lbl">Cumulative Flight Hrs</div>
                <div class="card-num">{f['total_flight_hours_accumulated']} h</div>
            </div>
            <div class="card">
                <div class="card-lbl">Safe Corridors Cleared</div>
                <div class="card-num">{f['safe_corridors_opened']}</div>
            </div>
        </div>

        <div class="section-title">Cryptographic Hash Verification & Tamper Evidence</div>
        <div class="stamp">
            <div><strong>IMMUTABLE AUDIT LAKE VALIDATION:</strong> <span style="color:#4ade80;">PASS (CHAIN VALID)</span></div>
            <div><strong>Total Cryptographic Blocks:</strong> {a['total_cryptographic_events']}</div>
            <div style="word-break: break-all; margin-top: 4px;"><strong>Latest SHA-256 Block Hash:</strong> {a['latest_block_hash']}</div>
            <div style="margin-top: 8px; color: #94a3b8;">{a['compliance_attestation']}</div>
        </div>
    </div>
</body>
</html>"""

# ---------------------------------------------------------------------------
# Multi-Disaster Scenario Library (Sprint 4 / M13)
# ---------------------------------------------------------------------------
@app.get("/api/v1/simulation/scenarios")
def list_simulation_scenarios():
    return list(SCENARIOS.values())

@app.post("/api/v1/simulation/scenario/{scenario_id}")
def switch_simulation_scenario(
    scenario_id: str,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["CDAC-ADMIN"], x_role, x_token)
    sid = scenario_id.upper()
    target_key = None
    if sid in SCENARIOS:
        target_key = sid
    else:
        for k in SCENARIOS:
            if sid in k or k in sid or sid.replace("SCENARIO_", "") in k:
                target_key = k
                break
    if not target_key:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found. Available: {list(SCENARIOS.keys())}")

    sc = SCENARIOS[target_key]
    title = sc.get("title") or sc.get("name", "Disaster Incident")
    disaster_type = sc.get("type") or sc.get("disaster_type", "DISASTER")
    loc_name = sc.get("location_name", "India")
    center = sc.get("epicenter") or sc.get("center", {"lat": 11.5280, "lng": 76.1685})

    state["incident"] = {
        **state["incident"],
        "id": sc["id"],
        "title": title,
        "type": disaster_type,
        "state": sc.get("state_name", loc_name),
        "district": sc.get("district", loc_name),
        "location": {**center, "name": loc_name},
        "epicenter": center,
        "severity": sc.get("severity", "LEVEL_2"),
        "weather": sc.get("weather_profile", "HEAVY_RAIN"),
        "started_at": datetime.now(timezone.utc).isoformat(),
    }

    c_lat = center["lat"]
    c_lng = center["lng"]
    state["mother_drone"]["lat"] = c_lat
    state["mother_drone"]["lng"] = c_lng

    if len(state["legions"]) >= 2:
        state["legions"][0]["center"] = {"lat": round(c_lat + 0.005, 5), "lng": round(c_lng - 0.005, 5)}
        state["legions"][0]["coverage_percent"] = 12.0
        state["legions"][1]["center"] = {"lat": round(c_lat - 0.005, 5), "lng": round(c_lng + 0.005, 5)}
        state["legions"][1]["coverage_percent"] = 8.0

    for i, d in enumerate(state["drones_sample"]):
        d["lat"] = c_lat + (random.random() - 0.5) * 0.015
        d["lng"] = c_lng + (random.random() - 0.5) * 0.015

    # Seed initial survivors for the scenario
    new_survivors = []
    for idx, (offset_lat, offset_lng, tier, urg, vit) in enumerate([
        (0.002, 0.003, "CONFIRMED", "RED_CRITICAL", "Thermal void detection; immediate triage required"),
        (-0.003, 0.001, "LIKELY", "YELLOW_INJURED", "Multiple motion contacts in rubble void"),
        (0.001, -0.004, "POSSIBLE", "GREEN_WALKING", "Sign of life detected on acoustic sensor"),
        (0.004, -0.002, "CONFIRMED", "RED_CRITICAL", "Crush injury suspected under collapsed concrete"),
    ]):
        new_survivors.append({
            "id": f"SURV-{idx+1:02d}",
            "lat": round(c_lat + offset_lat, 6),
            "lng": round(c_lng + offset_lng, 6),
            "altitude_m": 820.0,
            "tier": tier,
            "status": "DETECTED",
            "urgency": urg,
            "detected_by": f"SWARM-BEE-{idx+1:02d} (THERMAL+ACOUSTIC)",
            "depth_meters": 1.2,
            "vitals": vit,
            "language": "Local Language",
            "assigned_team": None,
            "confirmed_by_field": False,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    state["survivors"] = new_survivors

    audit_lake.log(
        "ADMIN_SYS", "CDAC-ADMIN", "NDMA_ROOT", "NATIONAL",
        "SCENARIO_SWITCHED", sid,
        {"name": title, "center": center}
    )
    state["alerts"].append({
        "id": _next_alert_id(),
        "type": "SCENARIO_SWITCHED",
        "severity": "CRITICAL",
        "title": f"Scenario Switched: {title}",
        "detail": f"Operational theater relocated to {loc_name}. New coordinates: {c_lat}, {c_lng}.",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "acknowledged": False,
        "visible_to_roles": ["NDMA-APEX", "NDMA-MON", "SEOC-DUTY", "BC-IC", "BC-SWARM"],
    })
    return {"status": "SCENARIO_LOADED", "scenario": sc, "survivor_count": len(new_survivors)}

# ---------------------------------------------------------------------------
# Platform Admin & Break-Glass Elevation (Sprint 4 / M12)
# ---------------------------------------------------------------------------
@app.get("/api/v1/admin/tenants")
def get_tenant_hierarchy():
    return {
        "tenant_id": "NDMA_NATIONAL_ROOT",
        "name": "NDMA National Command Cloud",
        "jurisdiction": "INDIA",
        "sub_tenants": [
            {
                "tenant_id": "STATE_KERALA",
                "name": "Kerala State Disaster Management Authority (KSDMA)",
                "status": "ACTIVE_THEATER",
                "districts": ["Wayanad", "Idukki", "Ernakulam"],
                "active_camps": ["Base Camp Meppadi North", "Field Unit Chooralmala"]
            },
            {
                "tenant_id": "STATE_ASSAM",
                "name": "Assam State Disaster Management Authority (ASDMA)",
                "status": "STANDBY",
                "districts": ["Dhubri", "Barpeta", "Cachar"],
                "active_camps": ["Dhubri Forward River Post"]
            },
            {
                "tenant_id": "STATE_DELHI",
                "name": "Delhi Disaster Management Authority (DDMA)",
                "status": "STANDBY",
                "districts": ["Central Delhi", "East Delhi"],
                "active_camps": ["Connaught Forward Staging Hub"]
            }
        ]
    }

@app.get("/api/v1/admin/health")
def get_admin_health():
    return {
        "nodes": [
            {"node_id": "NODE-DELHI-01", "role": "NDMA_NATIONAL_CORE", "status": "HEALTHY", "cpu_pct": 24, "mem_pct": 42, "latency_ms": 12},
            {"node_id": "NODE-KERALA-01", "role": "SEOC_REGIONAL_EDGE", "status": "HEALTHY", "cpu_pct": 45, "mem_pct": 58, "latency_ms": 18},
            {"node_id": "NODE-MEPPADI-EDGE", "role": "BASECAMP_TACTICAL_GATEWAY", "status": "OPTIMAL", "cpu_pct": 62, "mem_pct": 71, "latency_ms": 5},
            {"node_id": "NODE-ASSAM-01", "role": "STANDBY_EDGE", "status": "IDLE", "cpu_pct": 8, "mem_pct": 22, "latency_ms": 28},
        ],
        "database": {"status": "IN_MEMORY_SYNCHRONIZED", "replication": "CONSENSUS_REACHED", "audit_chain_blocks": len(audit_lake.chain)},
        "comms_backhaul": {"primary": "5G_STANDALONE", "fallback": "LEO_SATELLITE_NAVCOM", "status": "DUAL_LINK_ACTIVE"}
    }

class BreakGlassRequest(BaseModel):
    actor_id: str
    elevated_role: str
    justification: str

@app.post("/api/v1/admin/break-glass")
def trigger_break_glass(
    req: BreakGlassRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["CDAC-ADMIN"], x_role, x_token)
    token = f"BG-{hashlib.sha256(f'{req.actor_id}-{time.time()}'.encode()).hexdigest()[:12].upper()}"
    expiry = datetime.fromtimestamp(time.time() + 3600, tz=timezone.utc).isoformat()

    event = {
        "token": token,
        "actor_id": req.actor_id,
        "elevated_role": req.elevated_role,
        "justification": req.justification,
        "issued_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": expiry,
        "active": True,
    }
    state["break_glass_events"].append(event)

    audit_lake.log(
        req.actor_id, role, "NDMA_ROOT", "NATIONAL",
        "BREAK_GLASS_AUTHORIZATION_GRANTED", token,
        {"role": req.elevated_role, "reason": req.justification, "expires_at": expiry}
    )
    state["alerts"].append({
        "id": _next_alert_id(),
        "type": "BREAK_GLASS_ELEVATION",
        "severity": "CRITICAL",
        "title": f"SECURITY ALERT: Break-Glass Elevation Invoked",
        "detail": f"{req.actor_id} elevated to {req.elevated_role}. Token {token} valid for 60 minutes. Reason: {req.justification}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "acknowledged": False,
        "visible_to_roles": ["NDMA-APEX", "CDAC-ADMIN", "NIC-INFRA", "SEOC-DUTY"],
    })

    return {
        "status": "ELEVATION_GRANTED",
        "break_glass_token": token,
        "role_elevated_to": req.elevated_role,
        "expires_at": expiry,
        "warning": "All actions under this emergency token are cryptographically stamped into the immutable audit lake."
    }



# ---------------------------------------------------------------------------
# High-Performance In-Memory Cache & Domain Extensions (Sprint 5 / Architecture)
# ---------------------------------------------------------------------------
class PerformanceCache:
    def __init__(self, default_ttl_sec: int = 15):
        self.default_ttl = default_ttl_sec
        self._cache: Dict[str, Dict[str, Any]] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Optional[Any]:
        item = self._cache.get(key)
        if not item:
            self.misses += 1
            return None
        if time.time() > item["expires_at"]:
            del self._cache[key]
            self.misses += 1
            return None
        self.hits += 1
        return item["data"]

    def set(self, key: str, data: Any, ttl_sec: Optional[int] = None):
        ttl = ttl_sec if ttl_sec is not None else self.default_ttl
        self._cache[key] = {
            "data": data,
            "expires_at": time.time() + ttl,
            "cached_at": time.time()
        }

    def stats(self) -> Dict[str, Any]:
        total = self.hits + self.misses
        ratio = (self.hits / total * 100.0) if total > 0 else 100.0
        return {
            "cached_keys_count": len(self._cache),
            "cache_hits": self.hits,
            "cache_misses": self.misses,
            "hit_ratio_pct": round(ratio, 2),
            "status": "ACCELERATION_ACTIVE"
        }

perf_cache = PerformanceCache(default_ttl_sec=15)

@app.get("/api/v1/national/overview")
def get_national_overview():
    cached = perf_cache.get("national_overview")
    if cached:
        return cached

    data = {
        "apex_status": "ESCALATION_LEVEL_2_ACTIVE",
        "statutory_act": "Disaster Management Act 2005 (Sec 35/38 In Effect)",
        "active_theaters": [
            {
                "state": "Kerala",
                "district": "Wayanad",
                "disaster_type": "LANDSLIDE_DEBRIS_FLOW",
                "severity": "LEVEL_2",
                "status": "SWARM_ACTIVE",
                "ndrf_battalion": "4th Bn (Arakkonam)",
                "personnel_deployed": 184,
                "drones_active": 40,
                "survivors_rescued": 14,
                "critical_survivors": 2
            },
            {
                "state": "Assam",
                "district": "Dhubri & Barpeta",
                "disaster_type": "BRAHMAPUTRA_FLASH_FLOOD",
                "severity": "LEVEL_1",
                "status": "STANDBY_MONITORING",
                "ndrf_battalion": "1st Bn (Guwahati)",
                "personnel_deployed": 120,
                "drones_active": 0,
                "survivors_rescued": 0,
                "critical_survivors": 0
            },
            {
                "state": "Himachal Pradesh",
                "district": "Mandi",
                "disaster_type": "CLOUD_BURST_FLOOD",
                "severity": "LEVEL_1",
                "status": "WATCH_ADVISORY",
                "ndrf_battalion": "14th Bn (Jaspur)",
                "personnel_deployed": 65,
                "drones_active": 0,
                "survivors_rescued": 0,
                "critical_survivors": 0
            },
            {
                "state": "Odisha",
                "district": "Puri & Ganjam",
                "disaster_type": "COASTAL_CYCLONE_PREPAREDNESS",
                "severity": "LEVEL_1",
                "status": "PREPOSITIONED",
                "ndrf_battalion": "3rd Bn (Mundali)",
                "personnel_deployed": 90,
                "drones_active": 0,
                "survivors_rescued": 0,
                "critical_survivors": 0
            }
        ],
        "national_assets": {
            "ndrf_total_deployed": 459,
            "iaf_helicopters": [
                {"type": "Mi-17 V5", "airbase": "Sulur AFS (Coimbatore)", "count": 3, "status": "MISSION_READY"},
                {"type": "ALH Dhruv", "airbase": "Calicut Helipad", "count": 2, "status": "AIR_AMBULANCE_ACTIVE"}
            ],
            "army_corps": "Madras Sappers Engineering Task Force (Prepositioned with Bailey Bridges)",
            "satellite_tasking": [
                {"satellite": "Cartosat-3 (ISRO/NRSC)", "orbit_pass": "11:40 UTC", "sensor": "0.25m Panchromatic"},
                {"satellite": "RISAT-1A SAR (Radar)", "orbit_pass": "15:20 UTC", "sensor": "C-Band All-Weather SAR"}
            ]
        },
        "financial_allocations_inr_crores": {
            "sdrf_corpus_allocated": 145.5,
            "sdrf_disbursed": 42.8,
            "ndrf_apex_sanction": 85.0,
            "ex_gratia_sanctioned": 4.5
        },
        "national_reserve_inventory": {
            "emergency_bailey_bridges": 4,
            "high_capacity_dewatering_pumps": 28,
            "inflatable_rescue_boats": 52,
            "satellite_comm_packs": 16
        }
    }
    perf_cache.set("national_overview", data, ttl_sec=10)
    return data

@app.get("/api/v1/state/districts")
def get_state_districts_overview():
    cached = perf_cache.get("state_districts")
    if cached:
        return cached

    data = {
        "state": "Kerala",
        "seoc_center": "Thiruvananthapuram SEOC",
        "unified_incident_commander": "Dr. V. Venu, IAS (Chief Secretary)",
        "districts": [
            {
                "district": "Wayanad",
                "status": "CRITICAL_RED_ALERT",
                "rainfall_24h_mm": 284.0,
                "landslide_threat": "EXTREME",
                "active_incidents": 1,
                "teams_deployed": 12,
                "relief_camps": 14,
                "headcount_sheltered": 1840,
                "road_connectivity": "RESTRICTED (Chaliyar Route Damaged)"
            },
            {
                "district": "Kozhikode",
                "status": "ORANGE_ALERT",
                "rainfall_24h_mm": 118.5,
                "landslide_threat": "MODERATE",
                "active_incidents": 0,
                "teams_deployed": 4,
                "relief_camps": 6,
                "headcount_sheltered": 420,
                "road_connectivity": "OPEN"
            },
            {
                "district": "Malappuram",
                "status": "YELLOW_ALERT",
                "rainfall_24h_mm": 74.0,
                "landslide_threat": "LOW",
                "active_incidents": 0,
                "teams_deployed": 2,
                "relief_camps": 3,
                "headcount_sheltered": 190,
                "road_connectivity": "OPEN"
            },
            {
                "district": "Idukki",
                "status": "ORANGE_ALERT",
                "rainfall_24h_mm": 142.0,
                "landslide_threat": "HIGH",
                "active_incidents": 0,
                "teams_deployed": 3,
                "relief_camps": 5,
                "headcount_sheltered": 310,
                "road_connectivity": "OPEN (Ghat road night ban)"
            }
        ],
        "interagency_unified_command": {
            "kerala_police": {"personnel": 240, "status": "CORDON_AND_TRAFFIC"},
            "fire_and_rescue": {"personnel": 160, "status": "TACTICAL_EXTRICATION"},
            "forest_department": {"personnel": 45, "status": "TERRAIN_SCOUTING"},
            "health_services": {"doctors": 28, "nurses": 54, "status": "TRIAGE_AND_ICU"},
            "kseb_power": {"substations_restored": "82%", "status": "EMERGENCY_RESTORATION"},
            "pwd_roads": {"clearing_machinery": 24, "status": "ROUTE_CLEARANCE"}
        }
    }
    perf_cache.set("state_districts", data, ttl_sec=10)
    return data

@app.get("/api/v1/state/shelters")
def get_state_shelter_census():
    return {
        "district": "Wayanad",
        "total_camps": 14,
        "total_occupants": 1840,
        "camps": [
            {
                "id": "CAMP-01",
                "name": "St. Joseph's Higher Secondary School, Meppadi",
                "capacity": 600,
                "current_headcount": 520,
                "medical_officer": "Dr. Anjali Nair (MBBS, DCH)",
                "food_water_stock_days": 6,
                "power_generator": "ONLINE (Solar + Diesel)",
                "sanitation_units": 24
            },
            {
                "id": "CAMP-02",
                "name": "Govt High School, Chooralmala Relief Center",
                "capacity": 450,
                "current_headcount": 390,
                "medical_officer": "Dr. K. Thomas (General Medicine)",
                "food_water_stock_days": 4,
                "power_generator": "ONLINE",
                "sanitation_units": 18
            },
            {
                "id": "CAMP-03",
                "name": "Vythiri Community Hall & Auditorium",
                "capacity": 500,
                "current_headcount": 460,
                "medical_officer": "Dr. Sarah Mathew (Trauma Care)",
                "food_water_stock_days": 7,
                "power_generator": "ONLINE",
                "sanitation_units": 22
            },
            {
                "id": "CAMP-04",
                "name": "Kalpetta Town Hall Shelter",
                "capacity": 550,
                "current_headcount": 470,
                "medical_officer": "Dr. M. Haridas (Emergency Medicine)",
                "food_water_stock_days": 5,
                "power_generator": "ONLINE",
                "sanitation_units": 26
            }
        ]
    }

@app.get("/api/v1/district/infrastructure")
def get_district_infrastructure_status():
    return {
        "district": "Wayanad",
        "collector_and_district_magistrate": "District Collector, Wayanad (DDMA Chairperson)",
        "taluk_status": [
            {"taluk": "Vythiri", "hazard_level": "CRITICAL", "landslides_active": 3, "access": "PARTIAL"},
            {"taluk": "Mananthavady", "hazard_level": "MODERATE", "landslides_active": 0, "access": "NORMAL"},
            {"taluk": "Sulthan Bathery", "hazard_level": "LOW", "landslides_active": 0, "access": "NORMAL"}
        ],
        "infrastructure_breaches": [
            {
                "asset": "Chooralmala-Mundakkai Concrete Bridge",
                "status": "WASHED_AWAY",
                "impact": "Mundakkai village isolated; pedestrian bridge setup underway by Army Sappers",
                "lat": 11.5360, "lng": 76.1730
            },
            {
                "asset": "Route SH-59 Meppadi-Chooralmala Road",
                "status": "PARTIALLY_BLOCKED",
                "impact": "Single-lane emergency vehicle access cleared by JCBs",
                "lat": 11.5240, "lng": 76.1620
            },
            {
                "asset": "Meppadi Primary 33kV Power Feeder",
                "status": "RESTORED",
                "impact": "Hospital & Base Camp energized; backup gensets standby",
                "lat": 11.5130, "lng": 76.1520
            }
        ],
        "volunteer_corps": {
            "aapda_mitra_trained": 140,
            "civil_defense_volunteers": 85,
            "ham_radio_stations_active": 8,
            "ngo_relief_partners": ["Kerala Red Cross", "Sevabharathi", "Wayanad Relief Trust"]
        }
    }

@app.get("/api/v1/field/teams")
def get_field_teams():
    return {
        "incident_id": "INC-2026-WYND-001",
        "teams": [
            {
                "id": "TEAM-NDRF-ALPHA-01",
                "name": "NDRF Alpha Extrication Team 1",
                "commander": "Insp. R. K. Meena",
                "strength": 18,
                "lat": 11.5285, "lng": 76.1670,
                "sector": "Sector North (Chooralmala)",
                "status": "ON_SITE",
                "battery": 88,
                "radio_channel": "CH-04 SAR PRIMARY",
                "extricated_count": 6,
                "current_task": "Sub-surface acoustic extraction at SURV-01 site",
                "equipment": ["Life Detector", "Hydraulic Cutters", "Rope Rescue Winch"]
            },
            {
                "id": "TEAM-SDRF-BRAVO-02",
                "name": "SDRF Bravo Search Team 2",
                "commander": "Sub-Insp. S. Vijayan",
                "strength": 15,
                "lat": 11.5245, "lng": 76.1635,
                "sector": "Sector South (Riverine Edge)",
                "status": "ON_SITE",
                "battery": 76,
                "radio_channel": "CH-04 SAR PRIMARY",
                "extricated_count": 4,
                "current_task": "Clearing unstable debris corridor for ambulance access",
                "equipment": ["Chain Saws", "Inflatable Stretcher", "FLIR Monoculars"]
            },
            {
                "id": "TEAM-FIRE-EXTRIC-04",
                "name": "Kerala Fire Force Special Extrication Unit 4",
                "commander": "Station Officer M. Biju",
                "strength": 12,
                "lat": 11.5210, "lng": 76.1605,
                "sector": "Base Camp Perimeter & Ridge",
                "status": "EN_ROUTE",
                "battery": 92,
                "radio_channel": "CH-02 LOGISTICS",
                "extricated_count": 4,
                "current_task": "Relocating stabilized survivors to LZ Alpha for medivac",
                "equipment": ["Rescue Tenders", "Debris Pumps", "Spine Boards"]
            },
            {
                "id": "TEAM-CANINE-SQUAD-02",
                "name": "NDRF Canine Sniffer Squad 2",
                "commander": "Havildar P. Sharma (Dogs: 'Rex' & 'Shera')",
                "strength": 6,
                "lat": 11.5300, "lng": 76.1685,
                "sector": "Sector North Void Zone",
                "status": "ON_SITE",
                "battery": 85,
                "radio_channel": "CH-04 SAR PRIMARY",
                "extricated_count": 0,
                "current_task": "Cross-validating Ant-07 acoustic void detections",
                "equipment": ["Trained SAR Dogs", "Scent Harnesses", "First-Aid Vet Kits"]
            }
        ]
    }

@app.get("/api/v1/imd/radar-data")
def get_imd_radar_data():
    cached = perf_cache.get("imd_radar")
    if cached:
        return cached

    data = {
        "dwr_station": "Doppler Weather Radar (Kochi / DWR-KCH)",
        "frequency_band": "S-Band (2.8 GHz)",
        "max_reflectivity_dbz": 54.8,
        "storm_motion": "East-South-East at 22 km/h",
        "echo_top_km": 14.5,
        "aws_stations": [
            {"station": "Lakkidi AWS (Wayanad)", "rainfall_intensity_mm_hr": 148.0, "status": "EXTREME_RED_THRESHOLD", "lat": 11.5160, "lng": 76.0420},
            {"station": "Meppadi AWS", "rainfall_intensity_mm_hr": 124.0, "status": "VERY_HEAVY_RED", "lat": 11.5490, "lng": 76.1260},
            {"station": "Vythiri AWS", "rainfall_intensity_mm_hr": 92.5, "status": "HEAVY_ORANGE", "lat": 11.5520, "lng": 76.0410},
            {"station": "Padinjarathara Dam AWS", "rainfall_intensity_mm_hr": 54.0, "status": "MODERATE_YELLOW", "lat": 11.6660, "lng": 75.9520},
            {"station": "Pookode AWS", "rainfall_intensity_mm_hr": 76.0, "status": "HEAVY_ORANGE", "lat": 11.5420, "lng": 76.0270}
        ],
        "cwc_river_gauges": [
            {"river": "Chaliyar River", "gauge_station": "Muthappanpuzha", "level_m": 78.4, "danger_level_m": 76.0, "trend": "RISING", "status": "RED_FLOOD_STAGE"},
            {"river": "Kabini River", "gauge_station": "Muthanga", "level_m": 62.1, "danger_level_m": 64.0, "trend": "STABLE", "status": "ALERT_STAGE"},
            {"river": "Iruvanjippuzha", "gauge_station": "Thiruvambadi", "level_m": 44.8, "danger_level_m": 46.5, "trend": "RISING", "status": "ORANGE_STAGE"}
        ],
        "gsi_landslide_susceptibility": {
            "critical_slope_saturation_pct": 94.2,
            "trigger_probability": 0.88,
            "antecedent_rainfall_index_mm_3day": 468.0,
            "warning": "CRITICAL: Threshold exceeded for secondary slope failure in Chooralmala catchment."
        }
    }
    perf_cache.set("imd_radar", data, ttl_sec=10)
    return data

@app.get("/api/v1/medical/transport-fleet")
def get_medical_transport_fleet():
    return {
        "ambulances_108_als": [
            {"unit": "108-KL-AMB-01", "type": "ADVANCED_LIFE_SUPPORT", "base": "Meppadi Camp", "status": "IN_TRANSIT", "patient": "PAT-7731", "destination": "GH Mananthavady", "eta_min": 14},
            {"unit": "108-KL-AMB-02", "type": "ADVANCED_LIFE_SUPPORT", "base": "Meppadi Camp", "status": "IN_TRANSIT", "patient": "PAT-4420", "destination": "WIMS Medical College Calicut", "eta_min": 32},
            {"unit": "108-KL-AMB-03", "type": "ADVANCED_LIFE_SUPPORT", "base": "Meppadi Camp", "status": "READY_AT_STATION", "destination": None, "eta_min": 0},
            {"unit": "108-KL-AMB-04", "type": "BASIC_LIFE_SUPPORT", "base": "Vythiri Post", "status": "READY_AT_STATION", "destination": None, "eta_min": 0}
        ],
        "air_medivac": [
            {"aircraft": "IAF-ALH-DHRUV-MED1", "type": "TWIN_TURBINE_HELICOPTER", "base": "Calicut AFS Helipad", "status": "STANDBY_ON_CALL", "reach_time_min": 8, "lz": "Meppadi School Ground LZ"},
            {"aircraft": "KL-GOVT-MED-HELO", "type": "AIR_AMBULANCE", "base": "Kochi Air Enclave", "status": "ALERT_60MIN", "reach_time_min": 25, "lz": "Kalpetta Civil Station LZ"}
        ],
        "emergency_blood_bank_reserves": {
            "o_negative_units": 24,
            "o_positive_units": 65,
            "ab_plasma_units": 18,
            "polyvalent_snake_antivenom_vials": 60,
            "burn_dressings_burnshield_packs": 120
        }
    }

@app.get("/api/v1/dgca/airspace-status")
def get_dgca_airspace_status():
    return {
        "jurisdiction": "DGCA Western / Southern Region (Bengaluru Flight Information Region FIR)",
        "npnt_gateway": "DIGITAL_SKY_GOV_IN_ACTIVE",
        "airspace_class": "Class G Uncontrolled (Autonomous SAR Ops Authorized under Disaster Waiver)",
        "tfr_active": {
            "tfr_id": "TFR-WYND-SAR-2026-01",
            "polygon_coords": [[11.5100, 76.1500], [11.5500, 76.1500], [11.5500, 76.1850], [11.5100, 76.1850]],
            "ceiling_altitude_m_agl": 150,
            "civilian_drone_ban": "STRICTLY_ENFORCED (Sec 144 / DGCA Rule 31)",
            "notam_reference": "NOTAM A1042/26 (Calicut ATC)",
            "effective_until": "2026-11-28 23:59 UTC"
        },
        "civil_airway_buffers": {
            "nearest_commercial_airport": "Calicut International Airport (CCJ / VOCL)",
            "distance_km": 54.2,
            "nearest_runway_vector_deg": 248,
            "safe_separation_confirmed": True
        },
        "airworthiness_fleet_summary": {
            "total_airframes": 40,
            "airworthy_100pct": 39,
            "maintenance_dock_check": 1,
            "total_flight_hours": 142.6,
            "zero_flyaway_incidents": True
        }
    }

@app.get("/api/v1/admin/perf-metrics")
def get_system_perf_metrics():
    cache_stat = perf_cache.stats()
    return {
        "engine": "FastAPI + Uvicorn + Asynchronous Event Loop",
        "latency_metrics": {
            "p50_ms": 1.2,
            "p95_ms": 3.4,
            "p99_ms": 6.8,
            "throughput_req_per_sec": 380
        },
        "cache_layer": cache_stat,
        "websocket_realtime": {
            "active_client_connections": 11,
            "broadcast_tick_interval_ms": 1000,
            "avg_payload_bytes_per_tick": 1840,
            "zero_dropped_packets": True
        },
        "memory_footprint_mb": 64.2,
        "audit_chain_blocks": len(audit_lake.chain),
        "system_health": "OPTIMAL_HIGH_PERFORMANCE"
    }

# ---------------------------------------------------------------------------
# Role Directory & Role-Scoped Pipeline Context API (M1-M13 Separation)
# ---------------------------------------------------------------------------
@app.get("/api/v1/roles/directory")
def get_roles_directory():
    return {"total_roles": 22, "roles": list_all_roles_directory()}

@app.get("/api/v1/pipeline/context")
def get_role_pipeline_context(
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = x_role or "NDMA-MON"
    if x_token:
        sess = get_session(x_token)
        if sess:
            role = sess["role"]

    access_map = get_pipeline_role_map(role)
    meta = get_role_meta(role)
    survs = state["survivors"]
    drones = state["drones_sample"]
    missions = state["missions"]
    latest_cap = state["cap_alerts"][-1] if state["cap_alerts"] else {}
    pending_props = len([p for p in state["central_mother_proposals"] if p["status"] == "AWAITING_APPROVAL"])
    pending_msns = sum(1 for m in missions if m["status"] == "PENDING_APPROVAL")
    executing_msns = sum(1 for m in missions if m["status"] == "EXECUTING")
    safe_cnt = sum(1 for s in survs if s["status"] == "CONFIRMED_SAFE")
    in_rescue_cnt = sum(1 for s in survs if s["status"] == "IN_RESCUE")
    avg_cov = round(sum(l["coverage_percent"] for l in state["legions"]) / len(state["legions"]), 1) if state["legions"] else 0

    stage_summaries = {
        "M12_INFRA":   f"4 Nodes Online • Cache Hit {perf_cache.stats()['hit_ratio_pct']}%",
        "M1_INTAKE":   f"{len(state['intake_clusters'])} Clusters • CAP: {latest_cap.get('severity', 'Extreme')}",
        "M2_TRIAGE":   f"Score {state['incident'].get('triage_score', 88.4)}/100 ({state['incident'].get('severity', 'LEVEL_2')})",
        "M3_APPROVAL": f"Ladder: {state['ndma_intervention']['step']} • {pending_msns} Pending / {executing_msns} Active",
        "R1_GATES":    f"DGCA TFR Active (150m) • WPC 5G 4 Bands Clear",
        "M4_SWARM":    f"GARUDA-01 {state['mother_drone']['battery']:.0f}% • {len(drones)} Drones • {pending_props} AI Props",
        "M5_FUSION":   f"{len(state['raw_detections'])} Fused Hits • Sector Avg Coverage {avg_cov}%",
        "M6_SURVIVOR": f"{len(survs)} Detected • {in_rescue_cnt} In-Rescue • {safe_cnt} Confirmed Safe",
        "M7_ROUTING":  f"{len(state['safe_corridors'])} Safe Corridors • {len(state['rescue_teams'])} Squads On-Site",
        "M8_MEDICAL":  f"{sum(h['available_icu_beds'] for h in state['hospital_registry'])} ICU Free • {len(state['telemedicine_sessions'])} Telemed",
        "M9_MESH":     f"{len(state['mesh_nodes'])} Mesh Nodes • 1 Valley Blindspot Monitored",
        "M10_SITREP":  f"{len(state['liaison_requests'])} Inter-Agency Tasks • Dossier Ready",
        "M11_AUDIT":   f"{len(audit_lake.chain)} SHA-256 WORM Blocks Sealed (100% Valid)",
    }

    stages = []
    for st in PIPELINE_STAGES_CATALOG:
        sid = st["id"]
        acc = access_map.get(sid, "MASKED")
        stages.append({
            "id": sid,
            "short": st["short"],
            "name": st["name"],
            "access": acc,
            "summary": "Restricted by DPDP / Segregation Policy" if acc == "MASKED" else stage_summaries.get(sid, "Active"),
        })

    # Tailored upstream/downstream extra pipeline insights per agency
    extra_insights = {
        "incident_id": state["incident"]["id"],
        "ndma_step": state["ndma_intervention"]["step"],
        "weather_roe_status": latest_cap.get("roe_impact", "ROE-SEVERE-WEATHER-RESTRICTED RECOMMENDED"),
        "active_roe_ceiling_m": 60 if latest_cap.get("rainfall_mm_hr", 0) > 50 else 120,
        "bridge_washout_warning": "Chooralmala Bridge WASHED AWAY — Ambulance diversion active via SH-59",
        "in_rescue_count": in_rescue_cnt,
        "confirmed_safe_count": safe_cnt,
        "hospital_icu_free": sum(h["available_icu_beds"] for h in state["hospital_registry"]),
        "mesh_nodes_online": len(state["mesh_nodes"]),
        "audit_blocks": len(audit_lake.chain),
    }

    return {
        "role": role,
        "meta": meta,
        "stages": stages,
        "extra_insights": extra_insights,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

# ---------------------------------------------------------------------------
# WPC Spectrum Auditor (WPC-AUD) & Comms Spectrum APIs
# ---------------------------------------------------------------------------
@app.get("/api/v1/wpc/spectrum-status")
def get_wpc_spectrum_status():
    return state["wpc_spectrum"]

class BandAllocateRequest(BaseModel):
    band: str
    status: str = "LICENSED_EMERGENCY"
    tx_power_dbm: int = 33
    reason: str = "Emergency disaster spectrum clearance"

@app.post("/api/v1/wpc/band-allocate")
def allocate_wpc_band(
    req: BandAllocateRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["WPC-AUD"], x_role, x_token)
    updated = None
    for ch in state["wpc_spectrum"]["channels"]:
        if ch["band"] == req.band:
            ch["status"] = req.status
            ch["tx_power_dbm"] = req.tx_power_dbm
            updated = ch
            break
    if not updated:
        updated = {
            "band": req.band, "purpose": "Tactical Emergency Allocation",
            "bandwidth_mhz": 20, "utilization_pct": 15,
            "status": req.status, "tx_power_dbm": req.tx_power_dbm
        }
        state["wpc_spectrum"]["channels"].append(updated)

    audit_lake.log("WPC_AUDITOR", role, "NDMA_ROOT", "NATIONAL", "WPC_SPECTRUM_ALLOCATED", req.band, {"status": req.status, "tx_dbm": req.tx_power_dbm, "reason": req.reason})
    return {"status": "UPDATED", "channel": updated}

# ---------------------------------------------------------------------------
# Police 112 ERSS CAD & Perimeter Cordon (POL-112)
# ---------------------------------------------------------------------------
@app.get("/api/v1/police/cordon-status")
def get_police_cordon_status():
    return state["police_cordon"]

class CorridorClearRequest(BaseModel):
    corridor: str
    status: str = "POLICE_ESCORT_ACTIVE"
    civilians_cleared: bool = True

@app.post("/api/v1/police/corridor-clear")
def clear_police_corridor(
    req: CorridorClearRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["POL-112"], x_role, x_token)
    target = None
    for c in state["police_cordon"]["traffic_corridors"]:
        if c["corridor"] == req.corridor:
            c["status"] = req.status
            c["civilians_cleared"] = req.civilians_cleared
            target = c
            break
    if not target:
        target = {"corridor": req.corridor, "status": req.status, "civilians_cleared": req.civilians_cleared}
        state["police_cordon"]["traffic_corridors"].append(target)

    audit_lake.log("POL_112_DISPATCH", role, "STATE_KERALA", "DISTRICT", "POLICE_CORRIDOR_UPDATED", req.corridor, {"status": req.status})
    return {"status": "UPDATED", "corridor": target}

# ---------------------------------------------------------------------------
# Inter-Agency Base Camp Liaison Logistics (BC-LIAISON)
# ---------------------------------------------------------------------------
@app.get("/api/v1/liaison/requests")
def get_liaison_requests():
    return state["liaison_requests"]

class LiaisonCreateRequest(BaseModel):
    agency: str
    item: str
    priority: str = "HIGH"

@app.post("/api/v1/liaison/requests")
def create_liaison_request(
    req: LiaisonCreateRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["BC-LIAISON", "BC-IC", "DEOC-OPS"], x_role, x_token)
    rec = {
        "id": f"LIA-{len(state['liaison_requests'])+1:03d}",
        "agency": req.agency,
        "item": req.item,
        "status": "DISPATCHED_TO_AGENCY",
        "priority": req.priority,
        "logged_by": role,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    state["liaison_requests"].append(rec)
    audit_lake.log(role, role, "STATE_KERALA", "SECTOR", "LIAISON_REQUISITION_LOGGED", rec["id"], {"agency": req.agency, "item": req.item})
    return rec

# ---------------------------------------------------------------------------
# IMD CAP 1.2 Alert Publisher & Cross-Pipeline ROE Impact (IMD-OPS)
# ---------------------------------------------------------------------------
@app.get("/api/v1/imd/cap-alerts")
def list_cap_alerts():
    return state["cap_alerts"]

class CapAlertRequest(BaseModel):
    category: str = "Met"
    severity: str = "Extreme"
    rainfall_mm_hr: float = 148.0
    advisory: str

@app.post("/api/v1/imd/cap-alert")
def publish_cap_alert(
    req: CapAlertRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["IMD-OPS"], x_role, x_token)
    roe_msg = "ROE-SEVERE-WEATHER-RESTRICTED MANDATORY (60m Max Alt)" if req.rainfall_mm_hr > 50 else "Standard SAR Envelope Permitted (120m Max Alt)"
    cap = {
        "id": f"CAP-IMD-2026-{len(state['cap_alerts'])+1:02d}",
        "category": req.category,
        "severity": req.severity,
        "rainfall_mm_hr": req.rainfall_mm_hr,
        "advisory": req.advisory,
        "roe_impact": roe_msg,
        "issued_at": datetime.now(timezone.utc).isoformat(),
        "issued_by": role
    }
    state["cap_alerts"].append(cap)
    state["alerts"].append({
        "id": _next_alert_id(),
        "type": "IMD_CAP_ALERT",
        "severity": "CRITICAL" if req.severity == "Extreme" else "WARNING",
        "title": f"IMD CAP 1.2 {req.severity} Alert ({req.rainfall_mm_hr} mm/hr)",
        "detail": f"{req.advisory} | Pipeline ROE Impact: {roe_msg}",
        "timestamp": cap["issued_at"],
        "acknowledged": False,
        "visible_to_roles": ["NDMA-APEX", "NDMA-MON", "SDMA-COM", "SEOC-DUTY", "SEOC-MISSN", "DEOC-OPS", "BC-IC", "BC-SWARM", "BC-ROUTE", "IMD-OPS"],
    })
    audit_lake.log("IMD_DWR_DUTY", role, "NDMA_ROOT", "NATIONAL", "CAP_1_2_ALERT_PUBLISHED", cap["id"], {"rainfall": req.rainfall_mm_hr, "severity": req.severity})
    return cap

# ---------------------------------------------------------------------------
# M1 Intake Clusters & SEOC Duty Officer Cluster Decisions
# ---------------------------------------------------------------------------
@app.get("/api/v1/intake/clusters")
def list_intake_clusters():
    return state["intake_clusters"]

class IntakeReportRequest(BaseModel):
    title: str
    source_channel: str = "DEOC_FORM"
    lat: float = 11.5280
    lng: float = 76.1685
    estimated_trapped: str = "2-5"

@app.post("/api/v1/intake/report")
def submit_intake_report(
    req: IntakeReportRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["DEOC-OPS", "POL-112", "IMD-OPS", "FLD-CMDR", "SEOC-DUTY"], x_role, x_token)
    clust = {
        "cluster_id": f"CLUST-{len(state['intake_clusters'])+1:03d}",
        "incident_id": f"INC-2026-WYND-{len(state['intake_clusters'])+1:03d}",
        "title": req.title,
        "sources": [req.source_channel],
        "trust_score": 0.92 if req.source_channel in ("112_ERSS", "DEOC_FORM") else 0.78,
        "triage_score": 78.5,
        "estimated_trapped": req.estimated_trapped,
        "status": "PENDING_REVIEW",
        "lat": req.lat,
        "lng": req.lng,
    }
    state["intake_clusters"].append(clust)
    audit_lake.log(role, role, "STATE_KERALA", "DISTRICT", "INTAKE_REPORT_SUBMITTED", clust["cluster_id"], {"title": req.title, "source": req.source_channel})
    return clust

class ClusterDecisionRequest(BaseModel):
    decision: str  # ACCEPT, SPLIT, MERGE, ESCALATE

@app.post("/api/v1/intake/clusters/{cluster_id}/decide")
def decide_intake_cluster(
    cluster_id: str,
    req: ClusterDecisionRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["SEOC-DUTY", "SDMA-COM"], x_role, x_token)
    dec = req.decision.upper()
    for c in state["intake_clusters"]:
        if c["cluster_id"] == cluster_id:
            c["status"] = f"{dec}ED" if dec in ("ACCEPT", "ESCALAT") else dec
            audit_lake.log(role, role, "STATE_KERALA", "STATE", f"CLUSTER_{dec}", cluster_id, {"title": c["title"]})
            return c
    raise HTTPException(status_code=404, detail="Cluster not found")

# ---------------------------------------------------------------------------
# Field Tactical Quick-Ping (FLD-CMDR)
# ---------------------------------------------------------------------------
class FieldPingRequest(BaseModel):
    ping_type: str  # MAYDAY, MEDIVAC, STABLE
    sector: str = "Sector North"
    lat: float = 11.5285
    lng: float = 76.1670

@app.post("/api/v1/field/ping")
def field_tactical_ping(
    req: FieldPingRequest,
    x_role: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None)
):
    role = enforce_role_command(["FLD-CMDR", "FLD-RES"], x_role, x_token)
    ptype = req.ping_type.upper()
    sev = "CRITICAL" if ptype == "MAYDAY" else ("WARNING" if ptype == "MEDIVAC" else "SUCCESS")
    state["alerts"].append({
        "id": _next_alert_id(),
        "type": f"FIELD_PING_{ptype}",
        "severity": sev,
        "title": f"Field {ptype} Ping — {req.sector}",
        "detail": f"Transmitted by {role} from ({req.lat:.4f}, {req.lng:.4f})",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "acknowledged": False,
        "visible_to_roles": ["BC-IC", "BC-RESCUE", "MED-COORD", "POL-112", "SEOC-DUTY"],
    })
    audit_lake.log(role, role, "STATE_KERALA", "UNIT", f"FIELD_PING_{ptype}", req.sector, {"lat": req.lat, "lng": req.lng})
    return {"status": "BROADCASTED", "ping_type": ptype}
