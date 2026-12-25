"""Core S9 triage service: idempotent consume -> triage -> atomic DB+outbox commit."""

import time
import uuid
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import (
    INCIDENTS_CONSUMED_TOTAL,
    INCIDENTS_DUPLICATE_TOTAL,
    OUTBOX_PENDING_GAUGE,
    TRIAGE_COMPLETED_TOTAL,
    TRIAGE_LATENCY_SECONDS,
    TRIAGE_METHOD_TOTAL,
)
from app.models import TriageOutbox, TriageResult
from app.schemas import TriageResultOut
from app.triage.engine import TriageEngine

logger = structlog.get_logger(__name__)


async def process_incident(
    incident: dict[str, Any],
    session: AsyncSession,
    engine: TriageEngine,
    *,
    bus: str = "unknown",
) -> TriageResult | None:
    """Idempotently triage an incident and commit TriageResult + flat TriageOutbox in one tx."""
    t0 = time.perf_counter()
    source = str(incident.get("source", "unknown"))
    INCIDENTS_CONSUMED_TOTAL.labels(bus=bus, source=source).inc()

    raw_inc_id = incident["id"]
    incident_id = (
        uuid.UUID(str(raw_inc_id)) if not isinstance(raw_inc_id, uuid.UUID) else raw_inc_id
    )

    existing = await session.scalar(
        select(TriageResult).where(TriageResult.incident_id == incident_id)
    )
    if existing is not None:
        INCIDENTS_DUPLICATE_TOTAL.labels(bus=bus).inc()
        logger.info("s9.consume.duplicate", bus=bus, incident_id=str(incident_id))
        return existing

    result = await engine.run({**incident, "id": incident_id})
    row = TriageResult(**result)
    flat_payload = TriageResultOut.model_validate(row).model_dump(mode="json")

    # Outbox stores FLAT TriageResult JSON (no {event, data} wrapper), matching S1 bus contract.
    outbox = TriageOutbox(
        id=uuid.uuid4(),
        incident_id=incident_id,
        payload=flat_payload,
        attempts=0,
        created_at=row.triaged_at,
    )

    session.add_all([row, outbox])
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        INCIDENTS_DUPLICATE_TOTAL.labels(bus=bus).inc()
        logger.info("s9.consume.duplicate", bus=bus, incident_id=str(incident_id))
        return None

    await session.refresh(row)
    TRIAGE_COMPLETED_TOTAL.labels(triage_level=row.triage_level).inc()
    TRIAGE_METHOD_TOTAL.labels(method=row.triage_method).inc()
    OUTBOX_PENDING_GAUGE.inc()
    TRIAGE_LATENCY_SECONDS.observe(time.perf_counter() - t0)

    logger.info(
        "s9.triage.completed",
        id=str(row.id),
        incident_id=str(row.incident_id),
        triage_level=row.triage_level,
        priority_score=row.priority_score,
        triage_method=row.triage_method,
        rule_matched=row.rule_matched,
    )
    return row


async def get_triage_by_incident_id(
    session: AsyncSession,
    incident_id: uuid.UUID,
) -> TriageResult | None:
    return await session.scalar(select(TriageResult).where(TriageResult.incident_id == incident_id))


async def list_triage_results(
    session: AsyncSession,
    *,
    triage_level: str | None = None,
    response_tier: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[TriageResult], int]:
    conditions = []
    if triage_level:
        conditions.append(TriageResult.triage_level == triage_level.strip().upper())
    if response_tier:
        conditions.append(TriageResult.response_tier == response_tier.strip().lower())

    count_stmt = select(func.count(TriageResult.id))
    items_stmt = (
        select(TriageResult).order_by(TriageResult.triaged_at.desc()).offset(offset).limit(limit)
    )
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        items_stmt = items_stmt.where(*conditions)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = list((await session.scalars(items_stmt)).all())
    return rows, total
