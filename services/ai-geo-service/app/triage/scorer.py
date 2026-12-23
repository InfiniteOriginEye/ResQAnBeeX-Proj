"""
triage/scorer.py — Deterministic Triage Scorer (M2 Engine).
Implements the exact deterministic severity scoring and feature-attribution 
specification from SC&C Software Development Plan Vol. II (Section 7.2).
Byte-for-byte reproducible from inputs.
"""
import hashlib
import json
from typing import Dict, Any, List
from pydantic import BaseModel, Field

MODEL_VERSION = "XGB-M2-v1.4-DETERMINISTIC"

class TriageInput(BaseModel):
    disaster_type: str = Field(default="LANDSLIDE", description="LANDSLIDE, FLOOD, CYCLONE, EARTHQUAKE, URBAN_COLLAPSE")
    scale: int = Field(default=3, ge=1, le=5, description="Severity scale 1 (minor) to 5 (catastrophic)")
    population_density: str = Field(default="HIGH", description="LOW, MEDIUM, HIGH, CRITICAL")
    weather_severity: int = Field(default=4, ge=1, le=5, description="Weather risk 1 (clear) to 5 (extreme storm)")
    structural_vulnerability: str = Field(default="CRITICAL", description="LOW, MEDIUM, HIGH, CRITICAL")
    access_cutoff: bool = Field(default=True, description="Whether physical roads/bridges are severed")
    reported_trapped_min: int = Field(default=12, ge=0)
    reported_trapped_max: int = Field(default=25, ge=0)

class TriageResult(BaseModel):
    score: float
    severity_tier: str
    reproducibility_hash: str
    model_version: str
    feature_attributions: Dict[str, float]
    demand_list: Dict[str, int]
    ai_brief: str

def calculate_triage_score(inp: TriageInput) -> TriageResult:
    # 1. Deterministic weight mapping
    # Scale component (Max 25 pts)
    scale_pts = inp.scale * 5.0

    # Population density component (Max 25 pts)
    pop_map = {"LOW": 5.0, "MEDIUM": 12.0, "HIGH": 20.0, "CRITICAL": 25.0}
    pop_pts = pop_map.get(inp.population_density.upper(), 15.0)

    # Structural vulnerability component (Max 20 pts)
    struct_map = {"LOW": 4.0, "MEDIUM": 10.0, "HIGH": 16.0, "CRITICAL": 20.0}
    struct_pts = struct_map.get(inp.structural_vulnerability.upper(), 12.0)

    # Weather severity component (Max 15 pts)
    weather_pts = inp.weather_severity * 3.0

    # Access cutoff component (Max 15 pts)
    access_pts = 15.0 if inp.access_cutoff else 2.0

    raw_sum = scale_pts + pop_pts + struct_pts + weather_pts + access_pts
    final_score = min(100.0, max(0.0, round(raw_sum, 1)))

    # 2. Determine severity tier (Vol. II Section 7.2)
    if final_score >= 80.0:
        tier = "LEVEL_2" if final_score < 92.0 else "LEVEL_1"
    elif final_score >= 50.0:
        tier = "LEVEL_2"
    else:
        tier = "LEVEL_3"

    # 3. Calculate exact percentage attributions (SHAP style)
    denom = max(1.0, raw_sum)
    attributions = {
        "event_scale": round((scale_pts / denom) * 100.0, 1),
        "population_density": round((pop_pts / denom) * 100.0, 1),
        "structural_vulnerability": round((struct_pts / denom) * 100.0, 1),
        "weather_severity": round((weather_pts / denom) * 100.0, 1),
        "access_infrastructure_severed": round((access_pts / denom) * 100.0, 1),
    }

    # 4. Compute byte-for-byte reproducibility hash
    payload_str = json.dumps({
        "inputs": inp.model_dump(),
        "score": final_score,
        "model": MODEL_VERSION
    }, sort_keys=True)
    hash_code = hashlib.sha256(payload_str.encode()).hexdigest()

    # 5. Generate demand list (Vol. I Table 2 & Vol. II Table 2.2)
    is_high = final_score >= 70.0
    demand = {
        "mother_drones": 1,
        "legions": 2 if is_high else 1,
        "ant_drones": 60 if is_high else 30,
        "bee_drones": 60 if is_high else 30,
        "med_drones": 16 if is_high else 8,
        "relay_drones": 6 if inp.access_cutoff else 3,
        "human_rescue_teams": 4 if is_high else 2,
        "backup_teams_on_standby": 2,  # The 2-plus-2 rule of Vol. I
    }

    # 6. Generate structured AI briefing
    brief = (
        f"Automated M2 Triage Assessment ({MODEL_VERSION}): Severity Score {final_score}/100 [{tier}]. "
        f"Disaster profile: {inp.disaster_type} (Scale {inp.scale}/5) in {inp.population_density} population zone. "
        f"Structural vulnerability assessed as {inp.structural_vulnerability}. "
        f"Physical road access is {'severed; air/drone delivery mandatory' if inp.access_cutoff else 'partially open'}. "
        f"Estimated trapped victims: {inp.reported_trapped_min}–{inp.reported_trapped_max} individuals. "
        f"Recommendation: Immediate deployment of {demand['legions']} Legions with {demand['ant_drones']} Ant and "
        f"{demand['bee_drones']} Bee scouting units under ROE envelope approval."
    )

    return TriageResult(
        score=final_score,
        severity_tier=tier,
        reproducibility_hash=hash_code,
        model_version=MODEL_VERSION,
        feature_attributions=attributions,
        demand_list=demand,
        ai_brief=brief
    )
