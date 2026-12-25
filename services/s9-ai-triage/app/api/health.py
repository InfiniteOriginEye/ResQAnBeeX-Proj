"""Health endpoint with flat consumers map and degraded-state detection."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.ml.drift import get_drift_health
from app.ml.versioning import list_available_versions
from app.models import TriageDlq, TriageOutbox

router = APIRouter()


class OutboxHealth(BaseModel):
    pending: int
    oldest_pending_seconds: float | None


class DlqHealth(BaseModel):
    recent: int
    total: int


class ConsumersHealth(BaseModel):
    kafka: str
    nats: str


class DriftHealth(BaseModel):
    enabled: bool
    last_checked_at: str | None
    last_check_result: str | None
    drifted: bool
    distribution: dict[str, float]
    confidence_mean: float | None
    baseline_distribution: dict[str, float]
    baseline_confidence_mean: float | None


class MlHealth(BaseModel):
    enabled: bool
    model_loaded: bool
    model_version: str | None
    model_accuracy: float | None
    confidence_threshold: float | None
    versions_available: int = 0
    drift: DriftHealth | None = None


class HealthResponse(BaseModel):
    status: str
    db: str
    event_bus_mode: str
    consumers: ConsumersHealth
    outbox: OutboxHealth
    dlq: DlqHealth
    ml: MlHealth


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    consumer = request.app.state.consumer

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
                        select(func.count(TriageOutbox.id)).where(
                            TriageOutbox.published_at.is_(None)
                        )
                    )
                )
                or 0
            )
            oldest_created = await session.scalar(
                select(func.min(TriageOutbox.created_at)).where(TriageOutbox.published_at.is_(None))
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
                        select(func.count(TriageDlq.id)).where(TriageDlq.failed_at > dlq_cutoff)
                    )
                )
                or 0
            )
            dlq_total = int((await session.scalar(select(func.count(TriageDlq.id)))) or 0)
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

    consumer_map = (
        consumer.statuses()
        if hasattr(consumer, "statuses")
        else {"kafka": "disabled", "nats": "disabled"}
    )
    if any(state == "stopped" for state in consumer_map.values()):
        overall = "degraded"

    ml_hook = getattr(request.app.state, "ml_hook", None)
    drift_dict, drift_degraded = get_drift_health(settings, now)
    if drift_degraded:
        overall = "degraded"
    versions_available = len(list_available_versions())
    ml_health = MlHealth(
        enabled=bool(settings.ml_enabled),
        model_loaded=bool(getattr(ml_hook, "model_loaded", False)),
        model_version=getattr(ml_hook, "model_version", None),
        model_accuracy=getattr(ml_hook, "model_accuracy", None),
        confidence_threshold=(
            getattr(ml_hook, "confidence_threshold", None)
            if ml_hook is not None
            else settings.ml_confidence_threshold
        ),
        versions_available=versions_available,
        drift=DriftHealth(**drift_dict),
    )

    return HealthResponse(
        status=overall,
        db=db_status,
        event_bus_mode=settings.event_bus_mode,
        consumers=ConsumersHealth(
            kafka=consumer_map.get("kafka", "disabled"),
            nats=consumer_map.get("nats", "disabled"),
        ),
        outbox=OutboxHealth(
            pending=outbox_pending,
            oldest_pending_seconds=oldest_pending_seconds,
        ),
        dlq=DlqHealth(recent=dlq_recent, total=dlq_total),
        ml=ml_health,
    )
