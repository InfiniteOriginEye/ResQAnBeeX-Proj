"""Core S1 incident ingestion and query service logic (transactional outbox)."""

import time
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.enrich import EnrichmentRules, enrich_incident
from app.metrics import (
    INCIDENTS_DUPLICATE_TOTAL,
    INCIDENTS_INGESTED_TOTAL,
    INGEST_LATENCY_SECONDS,
    OUTBOX_PENDING_GAUGE,
)
from app.models import Incident, IncidentOutbox
from app.schemas import IncidentCreate, IncidentOut

logger = structlog.get_logger(__name__)


class DuplicateIncidentError(Exception):
    """Raised when (source, source_event_id) already exists."""

    def __init__(self, source: str, source_event_id: str) -> None:
        self.source = source
        self.source_event_id = source_event_id
        super().__init__(
            f"Duplicate incident for source={source} source_event_id={source_event_id}"
        )


async def ingest_incident(
    session: AsyncSession,
    payload: IncidentCreate,
    rules: EnrichmentRules,
    ws_manager: Any | None = None,
    *,
    geohash_precision: int = 7,
    recency_window_seconds: int = 3600,
) -> Incident:
    """Validate, enrich, persist Incident + IncidentOutbox in ONE tx, then broadcast WS.

    Bus publishing (NATS/Kafka) is performed exclusively by the background outbox sweeper,
    never inline before or after the request transaction.
    """
    t0 = time.perf_counter()

    existing_stmt = select(Incident.id).where(
        Incident.source == payload.source,
        Incident.source_event_id == payload.source_event_id,
    )
    existing_id = await session.scalar(existing_stmt)
    if existing_id is not None:
        INCIDENTS_DUPLICATE_TOTAL.labels(source=payload.source).inc()
        logger.info(
            "incident.duplicate",
            source=payload.source,
            source_event_id=payload.source_event_id,
        )
        raise DuplicateIncidentError(payload.source, payload.source_event_id)

    ingested_at = datetime.now(UTC)
    enriched = enrich_incident(
        incident_type=payload.incident_type,
        incoming_severity=payload.severity,
        latitude=payload.latitude,
        longitude=payload.longitude,
        occurred_at=payload.occurred_at,
        ingested_at=ingested_at,
        rules=rules,
        geohash_precision=geohash_precision,
        recency_window_seconds=recency_window_seconds,
    )

    incident = Incident(
        id=uuid.uuid4(),
        source=payload.source,
        source_event_id=payload.source_event_id,
        channel=payload.channel.value,
        incident_type=payload.incident_type,
        severity=enriched.severity.value,
        original_severity=payload.severity.value,
        title=payload.title,
        description=payload.description,
        latitude=payload.latitude,
        longitude=payload.longitude,
        geohash=enriched.geohash,
        is_recent=enriched.is_recent,
        metadata_json=payload.metadata_json,
        occurred_at=payload.occurred_at,
        ingested_at=ingested_at,
    )

    event_payload = IncidentOut.model_validate(incident).model_dump(mode="json")
    outbox_row = IncidentOutbox(
        id=uuid.uuid4(),
        incident_id=incident.id,
        payload=event_payload,
        attempts=0,
        created_at=ingested_at,
    )

    session.add(incident)
    session.add(outbox_row)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        INCIDENTS_DUPLICATE_TOTAL.labels(source=payload.source).inc()
        logger.info(
            "incident.duplicate",
            source=payload.source,
            source_event_id=payload.source_event_id,
        )
        raise DuplicateIncidentError(payload.source, payload.source_event_id) from exc

    await session.refresh(incident)
    INCIDENTS_INGESTED_TOTAL.labels(
        source=incident.source,
        severity=incident.severity,
    ).inc()
    OUTBOX_PENDING_GAUGE.inc()
    INGEST_LATENCY_SECONDS.observe(time.perf_counter() - t0)

    if ws_manager is not None:
        await ws_manager.broadcast("incident.ingested", event_payload)

    logger.info(
        "incident.ingested",
        incident_id=str(incident.id),
        source=incident.source,
        channel=incident.channel,
        severity=incident.severity,
        ingested_at=incident.ingested_at.isoformat(),
    )
    return incident


async def get_incident(
    session: AsyncSession,
    incident_id: uuid.UUID,
) -> Incident | None:
    """Return a single Incident by primary key, or None if not found."""
    return await session.scalar(select(Incident).where(Incident.id == incident_id))


async def list_incidents(
    session: AsyncSession,
    *,
    severity: str | None = None,
    incident_type: str | None = None,
    source: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Incident], int]:
    """Return paginated incidents matching optional filters."""
    conditions = []
    if severity:
        conditions.append(Incident.severity == severity.strip().lower())
    if incident_type:
        conditions.append(Incident.incident_type == incident_type.strip().lower().replace(" ", "_"))
    if source:
        conditions.append(Incident.source == source.strip())

    count_stmt = select(func.count(Incident.id))
    items_stmt = select(Incident).order_by(Incident.ingested_at.desc()).offset(offset).limit(limit)

    if conditions:
        count_stmt = count_stmt.where(*conditions)
        items_stmt = items_stmt.where(*conditions)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = list((await session.scalars(items_stmt)).all())
    return rows, total
