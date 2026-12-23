from enum import Enum
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field

class DisasterType(str, Enum):
    FLASH_FLOOD = "FLASH_FLOOD"
    RIVERINE_FLOOD = "RIVERINE_FLOOD"
    URBAN_FLOOD = "URBAN_FLOOD"
    LANDSLIDE = "LANDSLIDE"
    GLOF = "GLOF"
    EARTHQUAKE = "EARTHQUAKE"
    CYCLONE = "CYCLONE"
    BUILDING_COLLAPSE = "BUILDING_COLLAPSE"
    INDUSTRIAL_GAS_LEAK = "INDUSTRIAL_GAS_LEAK"
    TRANSPORT_MASS_CASUALTY = "TRANSPORT_MASS_CASUALTY"

class IncidentSeverity(str, Enum):
    LEVEL_1 = "LEVEL_1"
    LEVEL_2 = "LEVEL_2"
    LEVEL_3 = "LEVEL_3"

class GeoCoordinate(BaseModel):
    latitude: float
    longitude: float
    altitude_meters: Optional[float] = None

class TriageInput(BaseModel):
    disaster_type: DisasterType
    raw_text: str
    location: GeoCoordinate
    estimated_casualties: Optional[int] = 0
    weather_condition: Optional[str] = "NORMAL"

class TriageResult(BaseModel):
    severity: IncidentSeverity
    triage_score: float = Field(ge=0.0, le=100.0)
    confidence: float = Field(ge=0.0, le=1.0)
    ai_brief: str
    recommended_swarm_count: int
    recommended_rescue_teams: int
    feature_contributions: Dict[str, float] = {}
