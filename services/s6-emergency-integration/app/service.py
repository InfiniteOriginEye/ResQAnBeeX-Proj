"""Core S6 orchestration: idempotency -> S1 fetch -> evaluate -> atomic DB+outbox commit."""

import time
import uuid

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.s1_client import IncidentNotFound, S1Client
from app.consumers.base import MalformedTriageError
from app.integration.evaluator import evaluate_dispatch
from app.metrics import (
    DISPATCH_DECIDED_TOTAL,
    DISPATCH_REASONS_TOTAL,
    EVALUATE_LATENCY_SECONDS,
    OUTBOX_PENDING_GAUGE,
    TRIAGE_CONSUMED_TOTAL,
    TRIAGE_DUPLICATE_TOTAL,
)
from app.models import DispatchDecision, IntegrationOutbox
from app.schemas import TriageIn, build_event_payload
from app.sources.base import HazardSource, ResourceSource

logger = structlog.get_logger(__name__)


async def process_triage(
    triage: TriageIn,
    session: AsyncSession,
    *,
    s1_client: S1Client,
    resource_source: ResourceSource,
    hazard_source: HazardSource,
    max_base_distance_km: float = 50.0,
    max_hazard_distance_km: float = 10.0,
    bus: str = "unknown",
) -> DispatchDecision | None:
    """Process one S9 TriageIn idempotently and persist DispatchDecision + outbox atomically."""
    TRIAGE_CONSUMED_TOTAL.labels(bus=bus).inc()

    existing = await session.scalar(
        select(DispatchDecision).where(DispatchDecision.triage_result_id == triage.id)
    )
    if existing is not None:
        TRIAGE_DUPLICATE_TOTAL.labels(bus=bus).inc()
        logger.info("s6.consume.duplicate", bus=bus, triage_result_id=str(triage.id))
        return existing

    try:
        incident = await s1_client.fetch_incident(triage.incident_id)
    except IncidentNotFound as exc:
        raise MalformedTriageError("s1_incident_not_found", str(exc)) from exc

    resources = await resource_source.list_available_resources(session)
    hazards = await hazard_source.list_active_hazards(session)

    t0 = time.perf_counter()
    decision_data = evaluate_dispatch(
        triage=triage,
        incident=incident,
        resources=resources,
        hazards=hazards,
        max_base_distance_km=max_base_distance_km,
        max_hazard_distance_km=max_hazard_distance_km,
    )
    EVALUATE_LATENCY_SECONDS.observe(time.perf_counter() - t0)

    topic = "dispatch.ready" if decision_data["decision"] == "ready" else "dispatch.blocked"
    decision_row = DispatchDecision(**decision_data)
    outbox_row = IntegrationOutbox(
        id=uuid.uuid4(),
        dispatch_decision_id=decision_row.id,
        incident_id=incident.id,
        topic=topic,
        payload=build_event_payload(decision_data),
        attempts=0,
        created_at=decision_row.decided_at,
    )

    session.add_all([decision_row, outbox_row])
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        TRIAGE_DUPLICATE_TOTAL.labels(bus=bus).inc()
        logger.info("s6.consume.duplicate", bus=bus, triage_result_id=str(triage.id))
        return None

    await session.refresh(decision_row)
    DISPATCH_DECIDED_TOTAL.labels(decision=decision_row.decision).inc()
    for reason in decision_row.reasons:
        prefix = reason.split(":", 1)[0]
        DISPATCH_REASONS_TOTAL.labels(reason_prefix=prefix).inc()
    OUTBOX_PENDING_GAUGE.inc()

    logger.info(
        "s6.dispatch.decided",
        id=str(decision_row.id),
        incident_id=str(decision_row.incident_id),
        triage_result_id=str(decision_row.triage_result_id),
        decision=decision_row.decision,
        nearest_base=decision_row.nearest_base,
    )
    return decision_row


async def get_dispatch_by_triage_id(
    session: AsyncSession,
    triage_result_id: uuid.UUID,
) -> DispatchDecision | None:
    return await session.scalar(
        select(DispatchDecision).where(DispatchDecision.triage_result_id == triage_result_id)
    )


async def list_dispatches(
    session: AsyncSession,
    *,
    decision: str | None = None,
    incident_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[DispatchDecision], int]:
    conditions = []
    if decision:
        conditions.append(DispatchDecision.decision == decision.strip().lower())
    if incident_id is not None:
        conditions.append(DispatchDecision.incident_id == incident_id)

    count_stmt = select(func.count(DispatchDecision.id))
    items_stmt = (
        select(DispatchDecision)
        .order_by(DispatchDecision.decided_at.desc())
        .offset(offset)
        .limit(limit)
    )
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        items_stmt = items_stmt.where(*conditions)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = list((await session.scalars(items_stmt)).all())
    return rows, total
