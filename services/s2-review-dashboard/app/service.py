"""Core S2 review workflow: ingest, approve, reject, escalate, SLA auto-approve, backfill."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from auth_guard import AccessLevel, ModuleCode, RoleCode, has_access
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import S1Client, S9Client
from app.metrics import (
    OUTBOX_PENDING_GAUGE,
    REVIEW_PENDING_COUNT,
    REVIEW_SLA_BREACH_COUNT,
    REVIEWS_CREATED_TOTAL,
    REVIEWS_DECIDED_TOTAL,
)
from app.models import ReviewAction, ReviewOutbox, ReviewRequest
from app.schemas import (
    ReviewQueueSummary,
    SlaStatsResponse,
    TriageIn,
    build_incident_approved_payload,
)

logger = structlog.get_logger(__name__)


class ReviewNotFound(Exception):
    pass


class InvalidTransition(Exception):
    pass


class InvalidEscalationTarget(Exception):
    pass


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _role_tier(role: RoleCode) -> int:
    if role in {RoleCode.SEOC_DUTY, RoleCode.SEOC_MISSN}:
        return 1
    if role == RoleCode.SDMA_COM:
        return 2
    if role in {RoleCode.NDMA_APEX, RoleCode.NDMA_MON, RoleCode.NDMA_AUD}:
        return 3
    return 0


def validate_escalation_target(source: RoleCode, target: RoleCode) -> tuple[bool, str | None]:
    """Validate escalation target using Phase 28 tier + M3_APPROVAL=FULL rule."""
    if source == RoleCode.NDMA_APEX:
        return False, "no higher-tier approver available"
    if target == source:
        return False, "cannot escalate to self"
    if not has_access(target, ModuleCode.M3_APPROVAL, AccessLevel.FULL):
        return False, f"target role {target.value} lacks M3_APPROVAL full access"
    if _role_tier(target) < _role_tier(source):
        return False, f"target tier {_role_tier(target)} < source tier {_role_tier(source)}"
    return True, None


def valid_escalation_targets(source: RoleCode) -> list[str]:
    if not has_access(source, ModuleCode.M3_APPROVAL, AccessLevel.READ):
        return []
    targets: list[str] = []
    for candidate in (RoleCode.SEOC_MISSN, RoleCode.SDMA_COM, RoleCode.NDMA_APEX):
        ok, _ = validate_escalation_target(source, candidate)
        if ok:
            targets.append(candidate.value)
    return targets


async def _refresh_pending_gauge(session: AsyncSession) -> int:
    cnt = int(
        (
            await session.scalar(
                select(func.count(ReviewRequest.id)).where(ReviewRequest.status == "pending")
            )
        )
        or 0
    )
    REVIEW_PENDING_COUNT.set(cnt)
    return cnt


async def _refresh_outbox_gauge(session: AsyncSession) -> int:
    cnt = int(
        (
            await session.scalar(
                select(func.count(ReviewOutbox.id)).where(ReviewOutbox.published_at.is_(None))
            )
        )
        or 0
    )
    OUTBOX_PENDING_GAUGE.set(cnt)
    return cnt


async def process_triage_completed(
    triage: TriageIn,
    session: AsyncSession,
    *,
    s1_client: S1Client | None = None,
    sla_seconds: int = 120,
    historical_cutoff_seconds: int = 300,
    publish_topic: str = "incidents.approved",
    bus: str = "unknown",
    now_override: datetime | None = None,
) -> tuple[ReviewRequest | None, bool]:
    """Process one flat `triage.completed` event idempotently.

    Returns (ReviewRequest | None, created_bool).
    Historical events (triaged_at older than `historical_cutoff_seconds`) are immediately
    auto-approved with `approved_by_role='system_backfill'` and enqueue `incidents.approved`.
    """
    existing = await session.scalar(
        select(ReviewRequest).where(ReviewRequest.triage_result_id == triage.id)
    )
    if existing is not None:
        return existing, False

    now = _utc(now_override) or datetime.now(UTC)
    triaged_at = _utc(triage.triaged_at) or now
    is_historical = (now - triaged_at).total_seconds() > historical_cutoff_seconds

    incident_title = ""
    incident_description = ""
    incident_type = ""
    severity = triage.triage_level.lower()
    city = ""
    if s1_client is not None:
        inc = await s1_client.fetch_incident(triage.incident_id)
        if inc is not None:
            incident_title = inc.title
            incident_description = inc.description
            incident_type = inc.incident_type
            severity = inc.severity
            city = (
                str(inc.metadata_json.get("city", ""))
                if isinstance(inc.metadata_json, dict)
                else ""
            )

    snapshot = triage.model_dump(mode="json")
    review_id = uuid.uuid4()
    initial_status = "auto_approved" if is_historical else "pending"
    approved_by = "system_backfill" if is_historical else None
    approval_method = "backfill" if is_historical else None
    decided_at = now if is_historical else None

    row = ReviewRequest(
        id=review_id,
        incident_id=triage.incident_id,
        triage_result_id=triage.id,
        status=initial_status,
        incident_title=incident_title,
        incident_description=incident_description,
        incident_type=incident_type,
        severity=severity,
        city=city,
        triage_level=triage.triage_level.upper(),
        response_tier=triage.response_tier,
        priority_score=triage.priority_score,
        triage_method=triage.triage_method,
        ml_confidence=triage.ml_confidence,
        triage_snapshot=snapshot,
        approved_by_role=approved_by,
        approval_method=approval_method,
        sla_deadline_at=now + timedelta(seconds=sla_seconds),
        triaged_at=triaged_at,
        decided_at=decided_at,
        created_at=now,
        updated_at=now,
    )
    action = ReviewAction(
        id=uuid.uuid4(),
        review_request_id=review_id,
        incident_id=triage.incident_id,
        action="auto_approved" if is_historical else "received",
        actor_role="system_backfill" if is_historical else f"bus:{bus}",
        details={"triage_result_id": str(triage.id), "historical": is_historical},
        created_at=now,
    )
    session.add_all([row, action])

    if is_historical:
        outbox = ReviewOutbox(
            id=uuid.uuid4(),
            review_request_id=review_id,
            incident_id=triage.incident_id,
            topic=publish_topic,
            payload=build_incident_approved_payload(
                review_id=review_id,
                incident_id=triage.incident_id,
                triage_result_id=triage.id,
                approved_by_role="system_backfill",
                approval_method="backfill",
                notes="historical auto-approval",
                approved_at=now,
                triage_snapshot=snapshot,
            ),
            attempts=0,
            created_at=now,
        )
        session.add(outbox)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(
            select(ReviewRequest).where(ReviewRequest.triage_result_id == triage.id)
        )
        return existing, False

    await session.refresh(row)
    REVIEWS_CREATED_TOTAL.labels(initial_status=initial_status).inc()
    await _refresh_pending_gauge(session)
    if is_historical:
        await _refresh_outbox_gauge(session)
    return row, True


async def approve_review(
    incident_id: uuid.UUID,
    session: AsyncSession,
    *,
    actor_role: str,
    notes: str | None = None,
    publish_topic: str = "incidents.approved",
) -> ReviewRequest:
    """Atomically approve a pending (or escalated, for target/higher tier) review."""
    row = await session.scalar(
        select(ReviewRequest)
        .where(ReviewRequest.incident_id == incident_id)
        .order_by(ReviewRequest.created_at.desc())
    )
    if row is None:
        raise ReviewNotFound(f"Review request not found for incident_id={incident_id}")

    if row.status in {"approved", "auto_approved"}:
        return row
    if row.status == "rejected":
        raise InvalidTransition("Cannot approve a rejected review")

    if row.status == "escalated":
        can_approve_escalated = actor_role == RoleCode.DEV.value
        if not can_approve_escalated:
            try:
                actor_enum = RoleCode(actor_role)
                target_enum = RoleCode(row.escalation_target) if row.escalation_target else None
                if (
                    has_access(actor_enum, ModuleCode.M3_APPROVAL, AccessLevel.FULL)
                    and target_enum is not None
                    and (
                        actor_enum == target_enum
                        or _role_tier(actor_enum) >= _role_tier(target_enum)
                    )
                ):
                    can_approve_escalated = True
            except ValueError:
                can_approve_escalated = False
        if not can_approve_escalated:
            raise InvalidTransition(
                f"Review is escalated to {row.escalation_target}; "
                f"caller {actor_role} cannot approve"
            )

    now = datetime.now(UTC)
    allowed_prev = row.status
    review_id = row.id
    res = await session.execute(
        update(ReviewRequest)
        .where(ReviewRequest.id == review_id, ReviewRequest.status == allowed_prev)
        .values(
            status="approved",
            approved_by_role=actor_role,
            approval_method="manual",
            notes=notes,
            decided_at=now,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        await session.rollback()
        fresh = await session.get(ReviewRequest, review_id)
        if fresh is not None and fresh.status in {"approved", "auto_approved"}:
            return fresh
        raise InvalidTransition("Review state changed concurrently")

    session.add(
        ReviewAction(
            id=uuid.uuid4(),
            review_request_id=review_id,
            incident_id=incident_id,
            action="approved",
            actor_role=actor_role,
            details={"notes": notes} if notes else {},
            created_at=now,
        )
    )
    session.add(
        ReviewOutbox(
            id=uuid.uuid4(),
            review_request_id=review_id,
            incident_id=incident_id,
            topic=publish_topic,
            payload=build_incident_approved_payload(
                review_id=review_id,
                incident_id=incident_id,
                triage_result_id=row.triage_result_id,
                approved_by_role=actor_role,
                approval_method="manual",
                notes=notes,
                approved_at=now,
                triage_snapshot=row.triage_snapshot,
            ),
            attempts=0,
            created_at=now,
        )
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        fresh = await session.get(ReviewRequest, review_id)
        assert fresh is not None
        return fresh

    await session.refresh(row)
    REVIEWS_DECIDED_TOTAL.labels(decision="approved", actor_role=actor_role).inc()
    await _refresh_pending_gauge(session)
    await _refresh_outbox_gauge(session)
    return row


async def reject_review(
    incident_id: uuid.UUID,
    session: AsyncSession,
    *,
    actor_role: str,
    reason: str,
) -> ReviewRequest:
    """Atomically reject a pending review (no outbox event emitted)."""
    row = await session.scalar(
        select(ReviewRequest)
        .where(ReviewRequest.incident_id == incident_id)
        .order_by(ReviewRequest.created_at.desc())
    )
    if row is None:
        raise ReviewNotFound(f"Review request not found for incident_id={incident_id}")
    if row.status == "rejected":
        return row
    if row.status != "pending":
        raise InvalidTransition(f"Cannot reject review in status={row.status}")

    now = datetime.now(UTC)
    review_id = row.id
    res = await session.execute(
        update(ReviewRequest)
        .where(ReviewRequest.id == review_id, ReviewRequest.status == "pending")
        .values(
            status="rejected",
            rejection_reason=reason,
            decided_at=now,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        await session.rollback()
        fresh = await session.get(ReviewRequest, review_id)
        if fresh is not None and fresh.status == "rejected":
            return fresh
        raise InvalidTransition("Review state changed concurrently")

    session.add(
        ReviewAction(
            id=uuid.uuid4(),
            review_request_id=row.id,
            incident_id=row.incident_id,
            action="rejected",
            actor_role=actor_role,
            details={"reason": reason},
            created_at=now,
        )
    )
    await session.commit()
    await session.refresh(row)
    REVIEWS_DECIDED_TOTAL.labels(decision="rejected", actor_role=actor_role).inc()
    await _refresh_pending_gauge(session)
    return row


async def escalate_review(
    incident_id: uuid.UUID,
    session: AsyncSession,
    *,
    actor_role: RoleCode,
    target_role_raw: str,
    reason: str,
) -> ReviewRequest:
    """Escalate a pending review to a valid higher-tier M3_APPROVAL=FULL role."""
    try:
        target_role = RoleCode(target_role_raw.strip())
    except ValueError as exc:
        raise InvalidEscalationTarget(f"Unknown target role: {target_role_raw}") from exc

    ok, err = validate_escalation_target(actor_role, target_role)
    if not ok:
        raise InvalidEscalationTarget(err or "Invalid escalation target")

    row = await session.scalar(
        select(ReviewRequest)
        .where(ReviewRequest.incident_id == incident_id)
        .order_by(ReviewRequest.created_at.desc())
    )
    if row is None:
        raise ReviewNotFound(f"Review request not found for incident_id={incident_id}")
    if row.status != "pending":
        raise InvalidTransition(f"Cannot escalate review in status={row.status}")

    now = datetime.now(UTC)
    res = await session.execute(
        update(ReviewRequest)
        .where(ReviewRequest.id == row.id, ReviewRequest.status == "pending")
        .values(
            status="escalated",
            escalation_target=target_role.value,
            escalation_reason=reason,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        await session.rollback()
        raise InvalidTransition("Review state changed concurrently")

    session.add(
        ReviewAction(
            id=uuid.uuid4(),
            review_request_id=row.id,
            incident_id=row.incident_id,
            action="escalated",
            actor_role=actor_role.value,
            details={"target_role": target_role.value, "reason": reason},
            created_at=now,
        )
    )
    await session.commit()
    await session.refresh(row)
    REVIEWS_DECIDED_TOTAL.labels(decision="escalated", actor_role=actor_role.value).inc()
    await _refresh_pending_gauge(session)
    return row


async def auto_approve_expired_sla(
    session: AsyncSession,
    *,
    publish_topic: str = "incidents.approved",
    now_override: datetime | None = None,
) -> int:
    """Atomically auto-approve all pending reviews past their SLA deadline."""
    now = _utc(now_override) or datetime.now(UTC)
    expired = list(
        (
            await session.scalars(
                select(ReviewRequest).where(
                    ReviewRequest.status == "pending",
                    ReviewRequest.sla_deadline_at <= now,
                )
            )
        ).all()
    )
    approved_count = 0
    for row in expired:
        res = await session.execute(
            update(ReviewRequest)
            .where(ReviewRequest.id == row.id, ReviewRequest.status == "pending")
            .values(
                status="auto_approved",
                approved_by_role="system_sla",
                approval_method="sla",
                notes="auto-approved on SLA timeout",
                decided_at=now,
                updated_at=now,
            )
        )
        if res.rowcount != 1:
            continue
        session.add(
            ReviewAction(
                id=uuid.uuid4(),
                review_request_id=row.id,
                incident_id=row.incident_id,
                action="auto_approved",
                actor_role="system_sla",
                details={"reason": "sla_timeout"},
                created_at=now,
            )
        )
        session.add(
            ReviewOutbox(
                id=uuid.uuid4(),
                review_request_id=row.id,
                incident_id=row.incident_id,
                topic=publish_topic,
                payload=build_incident_approved_payload(
                    review_id=row.id,
                    incident_id=row.incident_id,
                    triage_result_id=row.triage_result_id,
                    approved_by_role="system_sla",
                    approval_method="sla",
                    notes="auto-approved on SLA timeout",
                    approved_at=now,
                    triage_snapshot=row.triage_snapshot,
                ),
                attempts=0,
                created_at=now,
            )
        )
        try:
            await session.commit()
            approved_count += 1
            REVIEW_SLA_BREACH_COUNT.inc()
            REVIEWS_DECIDED_TOTAL.labels(decision="auto_approved", actor_role="system_sla").inc()
        except IntegrityError:
            await session.rollback()

    await _refresh_pending_gauge(session)
    await _refresh_outbox_gauge(session)
    return approved_count


async def backfill_historical_reviews(
    session: AsyncSession,
    *,
    s9_client: S9Client,
    s1_client: S1Client | None = None,
    sla_seconds: int = 120,
    historical_cutoff_seconds: int = 300,
    publish_topic: str = "incidents.approved",
) -> dict[str, int]:
    """Scan S9 triage results and backfill any missing review_requests as historical."""
    items = await s9_client.list_triage_results(limit=200)
    inserted = 0
    skipped = 0
    for raw in items:
        try:
            triage = TriageIn.model_validate(raw)
        except Exception:
            skipped += 1
            continue
        _row, created = await process_triage_completed(
            triage,
            session,
            s1_client=s1_client,
            sla_seconds=sla_seconds,
            historical_cutoff_seconds=0 if historical_cutoff_seconds >= 0 else 0,
            publish_topic=publish_topic,
            bus="backfill",
        )
        if created:
            inserted += 1
        else:
            skipped += 1
    return {"scanned": len(items), "inserted": inserted, "skipped": skipped}


async def list_reviews(
    session: AsyncSession,
    *,
    status_filter: str | None = None,
    city: str | None = None,
    severity: str | None = None,
    triage_method: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ReviewRequest], int, ReviewQueueSummary]:
    conds: list[Any] = []
    if status_filter:
        conds.append(ReviewRequest.status == status_filter.strip().lower())
    if city:
        conds.append(func.lower(ReviewRequest.city) == city.strip().lower())
    if severity:
        conds.append(func.lower(ReviewRequest.severity) == severity.strip().lower())
    if triage_method:
        conds.append(func.lower(ReviewRequest.triage_method) == triage_method.strip().lower())

    total = int((await session.scalar(select(func.count(ReviewRequest.id)).where(*conds))) or 0)
    rows = list(
        (
            await session.scalars(
                select(ReviewRequest)
                .where(*conds)
                .order_by(ReviewRequest.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )

    counts_rows = (
        await session.execute(
            select(ReviewRequest.status, func.count(ReviewRequest.id)).group_by(
                ReviewRequest.status
            )
        )
    ).all()
    counts = {st: int(cnt) for st, cnt in counts_rows}
    summary = ReviewQueueSummary(
        pending=counts.get("pending", 0),
        approved=counts.get("approved", 0),
        auto_approved=counts.get("auto_approved", 0),
        rejected=counts.get("rejected", 0),
        escalated=counts.get("escalated", 0),
    )
    return rows, total, summary


async def compute_sla_stats(session: AsyncSession) -> SlaStatsResponse:
    rows = list((await session.scalars(select(ReviewRequest))).all())
    total = len(rows)
    pending = sum(1 for r in rows if r.status == "pending")
    approved_manual = sum(1 for r in rows if r.status == "approved")
    auto_sla = sum(1 for r in rows if r.status == "auto_approved" and r.approval_method == "sla")
    auto_bf = sum(
        1 for r in rows if r.status == "auto_approved" and r.approval_method == "backfill"
    )
    rejected = sum(1 for r in rows if r.status == "rejected")
    escalated = sum(1 for r in rows if r.status == "escalated")
    decided_denom = approved_manual + auto_sla + rejected
    breach_rate = round(auto_sla / decided_denom, 4) if decided_denom > 0 else 0.0

    durations = [
        (_utc(r.decided_at) - _utc(r.created_at)).total_seconds()
        for r in rows
        if r.decided_at is not None and r.approval_method != "backfill"
    ]
    avg_sec = round(sum(durations) / len(durations), 2) if durations else None

    return SlaStatsResponse(
        total_reviews=total,
        pending=pending,
        approved_manual=approved_manual,
        auto_approved_sla=auto_sla,
        auto_approved_backfill=auto_bf,
        rejected=rejected,
        escalated=escalated,
        sla_breach_rate=breach_rate,
        avg_decision_seconds=avg_sec,
    )
