"""Health endpoint for S4/S5 Drone Stack."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.models import ConsumerDlq, DispatchOrder, Drone

router = APIRouter()


class ConsumersHealth(BaseModel):
    kafka: str
    nats: str


class DronesHealth(BaseModel):
    total: int
    busy: int
    idle: int
    offline: int


class DlqHealth(BaseModel):
    total: int
    recent: int


class HealthResponse(BaseModel):
    status: str
    db: str
    event_bus_mode: str
    consumers: ConsumersHealth
    s3_reachable: str
    drones: DronesHealth
    active_missions: int
    dlq: DlqHealth
    auto_complete_enabled: bool


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    sf = request.app.state.session_factory
    consumer = request.app.state.consumer
    s3_client = request.app.state.s3_client

    overall = "ok"
    db_status = "ok"
    drones_summary = DronesHealth(total=0, busy=0, idle=0, offline=0)
    active_missions = 0
    dlq_summary = DlqHealth(total=0, recent=0)

    try:
        cutoff = datetime.now(UTC) - timedelta(seconds=settings.health_degraded_dlq_window)
        async with sf() as session:
            await session.execute(text("SELECT 1"))
            rows = (
                await session.execute(
                    select(Drone.status, func.count(Drone.id)).group_by(Drone.status)
                )
            ).all()
            counts = {str(s): int(c) for s, c in rows}
            drones_summary = DronesHealth(
                total=sum(counts.values()),
                busy=counts.get("busy", 0),
                idle=counts.get("idle", 0),
                offline=counts.get("offline", 0),
            )
            active_missions = int(
                (
                    await session.scalar(
                        select(func.count(DispatchOrder.id)).where(
                            DispatchOrder.status.in_(["dispatched", "in_flight"])
                        )
                    )
                )
                or 0
            )
            dlq_total = int((await session.scalar(select(func.count(ConsumerDlq.id)))) or 0)
            dlq_recent = int(
                (
                    await session.scalar(
                        select(func.count(ConsumerDlq.id)).where(ConsumerDlq.failed_at >= cutoff)
                    )
                )
                or 0
            )
            dlq_summary = DlqHealth(total=dlq_total, recent=dlq_recent)
            if dlq_recent > 0:
                overall = "degraded"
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
        s3_reachable=s3_reachable,
        drones=drones_summary,
        active_missions=active_missions,
        dlq=dlq_summary,
        auto_complete_enabled=settings.auto_complete_on_arrival,
    )
