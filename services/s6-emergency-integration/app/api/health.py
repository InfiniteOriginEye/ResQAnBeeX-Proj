"""Health endpoint reporting DB, S1 reachability, consumers, outbox, DLQ, and seed counts."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.config_drift import get_config_drift_health
from app.fleet_sync import get_bootstrap_status
from app.models import Hazard, IntegrationDlq, IntegrationOutbox, Resource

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
    triage_kafka: str = "disabled"
    triage_nats: str = "disabled"
    fleet_state_kafka: str = "disabled"
    fleet_state_nats: str = "disabled"


class BootstrapHealth(BaseModel):
    enabled: bool
    completed: bool
    in_progress: bool
    last_attempt_at: str | None
    last_success_at: str | None
    last_error: str | None
    triage_consumer_gated: bool


class ConfigDriftHealth(BaseModel):
    enabled: bool
    last_checked_at: str | None
    last_check_result: str | None
    drifted: bool
    item_count: int
    oldest_drift_age_seconds: int | None
    grace_period_exceeded: bool | None


class HealthResponse(BaseModel):
    status: str
    db: str
    s1_reachable: str
    event_bus_mode: str
    consumers: ConsumersHealth
    bootstrap: BootstrapHealth
    config_drift: ConfigDriftHealth
    outbox: OutboxHealth
    dlq: DlqHealth
    resources_seeded: int
    hazards_seeded: int


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    consumer = request.app.state.consumer
    s1_client = request.app.state.s1_client

    db_status = "ok"
    overall = "ok"
    outbox_pending = 0
    oldest_pending_seconds: float | None = None
    dlq_recent = 0
    dlq_total = 0
    resources_seeded = 0
    hazards_seeded = 0

    now = datetime.now(UTC)
    dlq_cutoff = now - timedelta(seconds=settings.health_degraded_dlq_window)

    try:
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))

            outbox_pending = int(
                (
                    await session.scalar(
                        select(func.count(IntegrationOutbox.id)).where(
                            IntegrationOutbox.published_at.is_(None)
                        )
                    )
                )
                or 0
            )
            oldest_created = await session.scalar(
                select(func.min(IntegrationOutbox.created_at)).where(
                    IntegrationOutbox.published_at.is_(None)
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
                        select(func.count(IntegrationDlq.id)).where(
                            IntegrationDlq.failed_at > dlq_cutoff
                        )
                    )
                )
                or 0
            )
            dlq_total = int((await session.scalar(select(func.count(IntegrationDlq.id)))) or 0)
            resources_seeded = int((await session.scalar(select(func.count(Resource.id)))) or 0)
            hazards_seeded = int((await session.scalar(select(func.count(Hazard.id)))) or 0)
    except Exception:
        db_status = "fail"
        overall = "degraded"

    s1_ok = await s1_client.probe_health()
    s1_reachable = "ok" if s1_ok else "fail"
    if not s1_ok:
        overall = "degraded"

    if (
        oldest_pending_seconds is not None
        and oldest_pending_seconds > settings.health_degraded_outbox_age
    ):
        overall = "degraded"
    if dlq_recent > 0:
        overall = "degraded"

    bootstrap_info = get_bootstrap_status(settings)
    if bootstrap_info["enabled"]:
        if not bootstrap_info["completed"]:
            overall = "degraded"
        if bootstrap_info["last_error"] is not None:
            overall = "degraded"
        if bootstrap_info["last_success_at"] is not None:
            last_ok = datetime.fromisoformat(bootstrap_info["last_success_at"])
            last_ok_utc = (
                last_ok.replace(tzinfo=UTC) if last_ok.tzinfo is None else last_ok.astimezone(UTC)
            )
            if (now - last_ok_utc).total_seconds() > (settings.fleet_sync_interval_seconds * 3.0):
                overall = "degraded"

    consumer_map = (
        consumer.statuses()
        if hasattr(consumer, "statuses")
        else {"kafka": "disabled", "nats": "disabled"}
    )
    if bootstrap_info["triage_consumer_gated"]:
        consumer_map = {
            k: ("gated" if v != "disabled" else "disabled") for k, v in consumer_map.items()
        }

    fs_consumer = getattr(request.app.state, "fleet_state_consumer", None)
    fs_map = (
        fs_consumer.statuses()
        if fs_consumer is not None and hasattr(fs_consumer, "statuses")
        else {"fleet_state_kafka": "disabled", "fleet_state_nats": "disabled"}
    )
    combined_consumers = {**consumer_map, **fs_map}
    if any(state == "stopped" for state in combined_consumers.values()):
        overall = "degraded"

    triage_kafka = combined_consumers.get("kafka", "disabled")
    triage_nats = combined_consumers.get("nats", "disabled")

    drift_info = get_config_drift_health(settings, now=now)
    if (
        drift_info["enabled"]
        and drift_info["drifted"]
        and drift_info["grace_period_exceeded"] is True
    ):
        overall = "degraded"

    return HealthResponse(
        status=overall,
        db=db_status,
        s1_reachable=s1_reachable,
        event_bus_mode=settings.event_bus_mode,
        consumers=ConsumersHealth(
            kafka=triage_kafka,
            nats=triage_nats,
            triage_kafka=triage_kafka,
            triage_nats=triage_nats,
            fleet_state_kafka=combined_consumers.get("fleet_state_kafka", "disabled"),
            fleet_state_nats=combined_consumers.get("fleet_state_nats", "disabled"),
        ),
        bootstrap=BootstrapHealth(**bootstrap_info),
        config_drift=ConfigDriftHealth(**drift_info),
        outbox=OutboxHealth(
            pending=outbox_pending,
            oldest_pending_seconds=oldest_pending_seconds,
        ),
        dlq=DlqHealth(recent=dlq_recent, total=dlq_total),
        resources_seeded=resources_seeded,
        hazards_seeded=hazards_seeded,
    )
