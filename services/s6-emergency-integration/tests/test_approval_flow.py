"""Phase 28 tests for S6 consuming `incidents.approved` with `S6_APPROVAL_REQUIRED` rollback."""

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.config import Settings
from app.consumers.base import decode_triage_message, handle_raw_triage_message
from app.models import DispatchDecision
from app.schemas import IncidentIn, TriageIn
from app.service import process_triage
from app.sources import MemoryHazardSource, MemoryResourceSource
from tests.conftest import FakeS1Client


def _sample_triage() -> dict:
    return {
        "id": str(uuid.uuid4()),
        "incident_id": str(uuid.uuid4()),
        "triage_level": "HIGH",
        "response_tier": "state",
        "priority_score": 82,
        "resource_requirements": {"drones": 2, "personnel": 4, "equipment": []},
    }


def _sample_approved(triage_dict: dict, method: str = "manual") -> dict:
    return {
        "id": str(uuid.uuid4()),
        "incident_id": triage_dict["incident_id"],
        "triage_result_id": triage_dict["id"],
        "approved_by_role": "SEOC-MISSN" if method == "manual" else "system_backfill",
        "approval_method": method,
        "notes": "ok",
        "approved_at": datetime.now(UTC).isoformat(),
        "triage_snapshot": triage_dict,
    }


def test_s6_defaults_require_approval_and_subscribe_incidents_approved():
    s = Settings(S6_DATABASE_URL="sqlite+aiosqlite:///:memory:")
    assert s.approval_required is True
    assert s.kafka_consume_topic == "incidents.approved"
    assert s.nats_consume_subject == "incidents.approved"


async def test_approved_event_extracts_triage_snapshot_and_creates_decision(seeded_factory):
    t_dict = _sample_triage()
    approved_bytes = json.dumps(_sample_approved(t_dict)).encode("utf-8")
    inc = IncidentIn(
        id=uuid.UUID(t_dict["incident_id"]),
        incident_type="flood",
        severity="high",
        latitude=28.6139,
        longitude=77.2090,
    )
    s1 = FakeS1Client({t_dict["incident_id"]: inc})
    captured: list[TriageIn] = []

    async def _on(triage: TriageIn, bus: str):
        captured.append(triage)
        async with seeded_factory() as s:
            await process_triage(
                triage,
                s,
                s1_client=s1,
                resource_source=MemoryResourceSource(),
                hazard_source=MemoryHazardSource(),
                bus=bus,
            )

    assert await handle_raw_triage_message(approved_bytes, "kafka", _on, approval_required=True)
    assert len(captured) == 1
    assert str(captured[0].id) == t_dict["id"]

    # Duplicate / historical replay produces NO second DispatchDecision
    await handle_raw_triage_message(approved_bytes, "kafka", _on, approval_required=True)
    async with seeded_factory() as s:
        assert (await s.scalar(select(func.count(DispatchDecision.id)))) == 1


async def test_unapproved_flat_triage_rejected_when_approval_required():
    t_dict = _sample_triage()
    raw = json.dumps(t_dict).encode("utf-8")
    t, err = decode_triage_message(raw, approval_required=True)
    assert t is None
    assert err is not None and "approval_schema_invalid" in err


async def test_rollback_mode_accepts_flat_triage_completed():
    t_dict = _sample_triage()
    raw = json.dumps(t_dict).encode("utf-8")
    t, err = decode_triage_message(raw, approval_required=False)
    assert err is None
    assert t is not None and str(t.id) == t_dict["id"]
