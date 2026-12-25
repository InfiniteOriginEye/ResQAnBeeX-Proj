from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(
    title="ResQAnBeeX AI & Geospatial Service",
    description="Deterministic triage scoring, PydanticAI-guarded briefing, and hazard-aware routing",
    version="1.0.0"
)

@app.get("/health")
def health_check():
    return {"status": "HEALTHY", "service": "ai-geo-service"}
