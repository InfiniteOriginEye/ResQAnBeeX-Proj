"""Health endpoint with exact §4.5 JSON schema and degradation detection."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.models import IncidentDlq, IncidentOutbox

router = APIRouter()


class OutboxHealth(BaseModel):
    pending: int
    oldest_pending_seconds: float | None


class DlqHealth(BaseModel):
    recent: int
    total: int


class BusesHealth(BaseModel):
    nats: str
    kafka: str


class HealthResponse(BaseModel):
    status: str
    db: str
    event_bus_mode: str
    outbox: OutboxHealth
    dlq: DlqHealth
    buses: BusesHealth


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    publisher = request.app.state.publisher

    db_status = "ok"
    overall = "ok"
    outbox_pending = 0
    oldest_pending_seconds: float | None = None
    dlq_recent = 0
    dlq_total = 0

    now = datetime.now(UTC)
    dlq_cutoff = now - timedelta(seconds=settings.health_degraded_dlq_window)

    try:
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))

            outbox_pending = int(
                (
                    await session.scalar(
                        select(func.count(IncidentOutbox.id)).where(
                            IncidentOutbox.published_at.is_(None)
                        )
                    )
                )
                or 0
            )
            oldest_created = await session.scalar(
                select(func.min(IncidentOutbox.created_at)).where(
                    IncidentOutbox.published_at.is_(None)
                )
            )
            if oldest_created is not None:
                oldest_utc = (
                    oldest_created.replace(tzinfo=UTC)
                    if oldest_created.tzinfo is None
                    else oldest_created.astimezone(UTC)
                )
                oldest_pending_seconds = round(max(0.0, (now - oldest_utc).total_seconds()), 2)

            dlq_recent = int(
                (
                    await session.scalar(
                        select(func.count(IncidentDlq.id)).where(IncidentDlq.failed_at > dlq_cutoff)
                    )
                )
                or 0
            )
            dlq_total = int((await session.scalar(select(func.count(IncidentDlq.id)))) or 0)
    except Exception:
        db_status = "fail"
        overall = "degraded"

    if (
        oldest_pending_seconds is not None
        and oldest_pending_seconds > settings.health_degraded_outbox_age
    ):
        overall = "degraded"
    if dlq_recent > 0:
        overall = "degraded"

    bus_map = (
        publisher.bus_statuses()
        if hasattr(publisher, "bus_statuses")
        else {"nats": "disabled", "kafka": "disabled"}
    )

    return HealthResponse(
        status=overall,
        db=db_status,
        event_bus_mode=settings.event_bus_mode,
        outbox=OutboxHealth(
            pending=outbox_pending,
            oldest_pending_seconds=oldest_pending_seconds,
        ),
        dlq=DlqHealth(recent=dlq_recent, total=dlq_total),
        buses=BusesHealth(
            nats=bus_map.get("nats", "disabled"),
            kafka=bus_map.get("kafka", "disabled"),
        ),
    )
