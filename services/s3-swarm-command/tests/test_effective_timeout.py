"""Tests for compute_effective_timeout_at() across all mission states and override cases."""

import uuid
from datetime import UTC, datetime, timedelta

from app.events import compute_effective_timeout_at
from app.models import Mission


def _mission(
    *,
    status: str = "assigned",
    assigned_at: datetime | None = None,
    in_progress_at: datetime | None = None,
    last_touched_at: datetime | None = None,
    timeout_override_at: datetime | None = None,
) -> Mission:
    now = datetime.now(UTC)
    return Mission(
        id=uuid.uuid4(),
        dispatch_decision_id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        triage_result_id=uuid.uuid4(),
        status=status,
        assigned_at=assigned_at or now,
        in_progress_at=in_progress_at,
        last_touched_at=last_touched_at,
        timeout_override_at=timeout_override_at,
        created_at=assigned_at or now,
    )


def test_assigned_no_touch_no_override():
    base = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    m = _mission(status="assigned", assigned_at=base)
    assert compute_effective_timeout_at(m, 120) == base + timedelta(minutes=120)


def test_assigned_with_touch_uses_last_touched_at():
    base = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    touched = base + timedelta(minutes=45)
    m = _mission(status="assigned", assigned_at=base, last_touched_at=touched)
    assert compute_effective_timeout_at(m, 120) == touched + timedelta(minutes=120)


def test_assigned_with_future_override_wins():
    base = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    override = base + timedelta(hours=5)
    m = _mission(status="assigned", assigned_at=base, timeout_override_at=override)
    assert compute_effective_timeout_at(m, 120) == override


def test_assigned_with_past_override_falls_back_to_base():
    base = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    override = base + timedelta(minutes=30)
    m = _mission(status="assigned", assigned_at=base, timeout_override_at=override)
    assert compute_effective_timeout_at(m, 120) == base + timedelta(minutes=120)


def test_in_progress_uses_last_touched_at():
    base = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    touched = base + timedelta(minutes=90)
    m = _mission(
        status="in_progress",
        assigned_at=base,
        in_progress_at=base + timedelta(minutes=5),
        last_touched_at=touched,
    )
    assert compute_effective_timeout_at(m, 120) == touched + timedelta(minutes=120)


def test_override_equal_to_base_returns_same():
    base = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    exact = base + timedelta(minutes=120)
    m = _mission(status="assigned", assigned_at=base, timeout_override_at=exact)
    assert compute_effective_timeout_at(m, 120) == exact


def test_terminal_states_return_none():
    for st in ("completed", "aborted", "rejected"):
        m = _mission(status=st)
        assert compute_effective_timeout_at(m, 120) is None
