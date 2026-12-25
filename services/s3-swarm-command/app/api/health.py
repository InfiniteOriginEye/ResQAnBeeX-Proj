"""Health endpoint reporting DB, S1 reachability, consumers, outbox, DLQ, and fleet counts."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.models import DroneReservation, Mission, SwarmDlq, SwarmOutbox
from app.sweeper import get_sweeper_status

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


class TimeoutSweeperHealth(BaseModel):
    enabled: bool
    dry_run: bool
    poll_seconds: float
    last_run_started_at: str | None
    last_run_completed_at: str | None
    last_run_result: str | None
    last_aborted_count: int
    status: str


class SpilloverHealth(BaseModel):
    enabled: bool
    chains: dict[str, list[str]]


class HealthResponse(BaseModel):
    status: str
    db: str
    s1_reachable: str
    event_bus_mode: str
    consumers: ConsumersHealth
    outbox: OutboxHealth
    dlq: DlqHealth
    bases_loaded: int
    fleet_units_total: int
    active_reservations: dict[str, int]
    missions_by_status: dict[str, int]
    missions_in_flight: int
    uptime_seconds: float
    timeout_sweeper: TimeoutSweeperHealth
    spillover: SpilloverHealth


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    consumer = request.app.state.consumer
    s1_client = request.app.state.s1_client
    registry = request.app.state.fleet_registry

    db_status = "ok"
    overall = "ok"
    outbox_pending = 0
    oldest_pending_seconds: float | None = None
    dlq_recent = 0
    dlq_total = 0
    active_res: dict[str, int] = {"drone": 0, "personnel": 0, "equipment": 0}
    missions_by_status: dict[str, int] = {
        "assigned": 0,
        "in_progress": 0,
        "completed": 0,
        "aborted": 0,
        "rejected": 0,
    }

    now = datetime.now(UTC)
    dlq_cutoff = now - timedelta(seconds=settings.health_degraded_dlq_window)

    try:
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))

            outbox_pending = int(
                (
                    await session.scalar(
                        select(func.count(SwarmOutbox.id)).where(SwarmOutbox.published_at.is_(None))
                    )
                )
                or 0
            )
            oldest_created = await session.scalar(
                select(func.min(SwarmOutbox.created_at)).where(SwarmOutbox.published_at.is_(None))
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
                        select(func.count(SwarmDlq.id)).where(SwarmDlq.failed_at > dlq_cutoff)
                    )
                )
                or 0
            )
            dlq_total = int((await session.scalar(select(func.count(SwarmDlq.id)))) or 0)

            for utype in ("drone", "personnel", "equipment"):
                cnt = await session.scalar(
                    select(func.count(DroneReservation.id)).where(
                        DroneReservation.status == "reserved",
                        DroneReservation.unit_type == utype,
                    )
                )
                active_res[utype] = int(cnt or 0)

            status_rows = (
                await session.execute(
                    select(Mission.status, func.count(Mission.id)).group_by(Mission.status)
                )
            ).all()
            for st_name, cnt in status_rows:
                missions_by_status[str(st_name)] = int(cnt or 0)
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

    consumer_map = (
        consumer.statuses()
        if hasattr(consumer, "statuses")
        else {"kafka": "disabled", "nats": "disabled"}
    )
    if any(state == "stopped" for state in consumer_map.values()):
        overall = "degraded"

    started_at = getattr(request.app.state, "started_at", None)
    uptime_seconds = (
        round(max(0.0, (now - started_at).total_seconds()), 2) if started_at is not None else 0.0
    )
    sweeper_info = get_sweeper_status(settings=settings, uptime_seconds=uptime_seconds)
    if sweeper_info["enabled"] and sweeper_info["status"] == "stale":
        overall = "degraded"

    return HealthResponse(
        status=overall,
        db=db_status,
        s1_reachable=s1_reachable,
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
        bases_loaded=registry.base_count,
        fleet_units_total=registry.total_units(),
        active_reservations=active_res,
        missions_by_status=missions_by_status,
        missions_in_flight=missions_by_status["assigned"] + missions_by_status["in_progress"],
        uptime_seconds=uptime_seconds,
        timeout_sweeper=TimeoutSweeperHealth(**sweeper_info),
        spillover=SpilloverHealth(
            enabled=settings.spillover_enabled,
            chains=settings.resolved_spillover_chains(),
        ),
    )
