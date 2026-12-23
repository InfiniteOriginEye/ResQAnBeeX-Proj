"""
intake/dedup.py — Spatial-Temporal Incident Deduplication & Clustering Engine (M1).
Clusters multi-channel incident feeds (112 ERSS, DEOC, Citizen, Social Media)
into unified incident clusters with trust scores.
"""
import math
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

class RawIncidentReport(BaseModel):
    id: str
    source_channel: str = Field(description="112_ERSS, DEOC_FORM, CITIZEN_APP, SOCIAL_MEDIA")
    caller_name: Optional[str] = "Anonymous"
    disaster_type: str = "LANDSLIDE"
    lat: float
    lng: float
    timestamp: str
    details: str
    estimated_casualties: int = 0
    verified: bool = False

class IncidentCluster(BaseModel):
    cluster_id: str
    centroid_lat: float
    centroid_lng: float
    disaster_type: str
    primary_report_id: str
    report_count: int
    reports: List[RawIncidentReport]
    trust_score: float
    estimated_casualties_total: int
    is_duplicate_group: bool

def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0  # Earth radius in kilometers
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def parse_iso_time(ts_str: str) -> float:
    try:
        # replace Z if present
        clean = ts_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        return dt.timestamp()
    except Exception:
        return 0.0

CHANNEL_WEIGHTS = {
    "112_ERSS": 0.95,
    "DEOC_FORM": 0.90,
    "CITIZEN_APP": 0.70,
    "SOCIAL_MEDIA": 0.45,
}

def cluster_reports(
    reports: List[RawIncidentReport],
    max_dist_km: float = 0.75,
    max_time_diff_mins: float = 45.0
) -> List[IncidentCluster]:
    if not reports:
        return []

    clusters: List[List[RawIncidentReport]] = []

    for r in reports:
        assigned = False
        r_time = parse_iso_time(r.timestamp)

        for cluster in clusters:
            # Check proximity to first/primary report in cluster
            primary = cluster[0]
            primary_time = parse_iso_time(primary.timestamp)

            dist = haversine_distance_km(r.lat, r.lng, primary.lat, primary.lng)
            time_diff_mins = abs(r_time - primary_time) / 60.0

            if (dist <= max_dist_km and 
                time_diff_mins <= max_time_diff_mins and 
                r.disaster_type.upper() == primary.disaster_type.upper()):
                cluster.append(r)
                assigned = True
                break

        if not assigned:
            clusters.append([r])

    result: List[IncidentCluster] = []
    for idx, cl_reports in enumerate(clusters, 1):
        # Sort so that highest trust source is first
        cl_reports.sort(
            key=lambda x: (CHANNEL_WEIGHTS.get(x.source_channel, 0.5), 1 if x.verified else 0),
            reverse=True
        )
        primary = cl_reports[0]

        # Centroid
        avg_lat = sum(x.lat for x in cl_reports) / len(cl_reports)
        avg_lng = sum(x.lng for x in cl_reports) / len(cl_reports)

        # Trust score
        top_weight = CHANNEL_WEIGHTS.get(primary.source_channel, 0.5)
        # Bonus for corroboration
        corroboration_bonus = min(0.2, (len(cl_reports) - 1) * 0.05)
        trust_score = round(min(1.0, top_weight + corroboration_bonus), 2)

        est_casualties = max(x.estimated_casualties for x in cl_reports)

        result.append(IncidentCluster(
            cluster_id=f"CLUST-{idx:03d}",
            centroid_lat=round(avg_lat, 5),
            centroid_lng=round(avg_lng, 5),
            disaster_type=primary.disaster_type,
            primary_report_id=primary.id,
            report_count=len(cl_reports),
            reports=cl_reports,
            trust_score=trust_score,
            estimated_casualties_total=est_casualties,
            is_duplicate_group=len(cl_reports) > 1
        ))

    return result
