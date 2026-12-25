"""Health endpoint for S10 Analytics Service."""

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import text

from app.aggregation.refresher import get_refresh_status

router = APIRouter()


class ConsumersHealth(BaseModel):
    kafka: str
    nats: str


class RollupRefreshHealth(BaseModel):
    last_run_at: str | None
    last_run_result: str | None
    refresh_interval_seconds: float
    stale: bool


class HealthResponse(BaseModel):
    status: str
    db: str
    event_bus_mode: str
    consumers: ConsumersHealth
    rollup_refresh: RollupRefreshHealth
    s3_reachable: str


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    consumer = request.app.state.consumer
    s3_client = request.app.state.s3_client

    overall = "ok"
    db_status = "ok"
    try:
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "fail"
        overall = "degraded"

    consumer_map = (
        consumer.statuses()
        if hasattr(consumer, "statuses")
        else {"kafka": "disabled", "nats": "disabled"}
    )
    if any(state == "stopped" for state in consumer_map.values()):
        overall = "degraded"

    refresh_info = get_refresh_status(settings)
    if refresh_info["stale"]:
        overall = "degraded"

    s3_ok = await s3_client.probe_health(timeout_seconds=2.0)
    s3_reachable = "ok" if s3_ok else "fail"
    if not s3_ok:
        overall = "degraded"

    return HealthResponse(
        status=overall,
        db=db_status,
        event_bus_mode=settings.event_bus_mode,
        consumers=ConsumersHealth(
            kafka=consumer_map.get("kafka", "disabled"),
            nats=consumer_map.get("nats", "disabled"),
        ),
        rollup_refresh=RollupRefreshHealth(**refresh_info),
        s3_reachable=s3_reachable,
    )
