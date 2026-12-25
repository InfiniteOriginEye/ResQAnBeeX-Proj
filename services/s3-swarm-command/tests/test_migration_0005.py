"""Tests for Alembic migration 0005_mission_events_and_override (backfill + downgrade)."""

import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.config import SERVICE_ROOT


def _run_alembic(db_file: Path, *args: str) -> None:
    env = {
        **os.environ,
        "S3_DATABASE_URL": f"sqlite+aiosqlite:///{db_file.as_posix()}",
    }
    res = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"alembic {' '.join(args)} failed: {res.stderr}"


def test_migration_0005_fresh_backfill_and_downgrade(tmp_path: Path):
    fresh_db = tmp_path / "fresh_m5.db"
    _run_alembic(fresh_db, "upgrade", "head")

    conn = sqlite3.connect(fresh_db)
    m_cols = {r[1] for r in conn.execute("PRAGMA table_info(missions)")}
    e_cols = {r[1] for r in conn.execute("PRAGMA table_info(mission_events)")}
    conn.close()
    assert "timeout_override_at" in m_cols
    assert {"id", "mission_id", "event_type", "actor", "event_data", "created_at"}.issubset(e_cols)

    # Populated DB upgrade 0004 -> 0005
    pop_db = tmp_path / "pop_m5.db"
    _run_alembic(pop_db, "upgrade", "0004_in_progress_and_heartbeat")

    now = datetime.now(UTC)
    t0 = (now - timedelta(hours=3)).isoformat()
    t1 = (now - timedelta(hours=2)).isoformat()
    t2 = (now - timedelta(hours=1)).isoformat()

    id_done = uuid.uuid4().hex
    id_auto_abort = uuid.uuid4().hex
    id_man_abort = uuid.uuid4().hex
    id_ip_touched = uuid.uuid4().hex
    id_rejected = uuid.uuid4().hex

    conn = sqlite3.connect(pop_db)
    conn.executemany(
        "INSERT INTO missions "
        "(id, dispatch_decision_id, incident_id, triage_result_id, status, outcome_reason, "
        "nearest_base, assigned_at, rejected_at, in_progress_at, last_touched_at, "
        "completed_at, aborted_at, completion_reason, abort_reason, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                id_done,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                "completed",
                None,
                "base-delhi-01",
                t0,
                None,
                None,
                None,
                t2,
                None,
                "rescued",
                None,
                t0,
            ),
            (
                id_auto_abort,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                "aborted",
                None,
                "base-delhi-01",
                t0,
                None,
                None,
                None,
                None,
                t2,
                None,
                "auto_timeout_120m",
                t0,
            ),
            (
                id_man_abort,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                "aborted",
                None,
                "base-delhi-01",
                t0,
                None,
                None,
                None,
                None,
                t2,
                None,
                "hazard_emerged",
                t0,
            ),
            (
                id_ip_touched,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                "in_progress",
                None,
                "base-delhi-01",
                t0,
                None,
                t1,
                t2,
                None,
                None,
                None,
                None,
                t0,
            ),
            (
                id_rejected,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                uuid.uuid4().hex,
                "rejected",
                "insufficient_fleet_capacity",
                None,
                None,
                t0,
                None,
                None,
                None,
                None,
                None,
                None,
                t0,
            ),
        ],
    )
    conn.commit()
    conn.close()

    _run_alembic(pop_db, "upgrade", "head")

    conn = sqlite3.connect(pop_db)

    def _ev(mid: str) -> list[tuple[str, str]]:
        return conn.execute(
            "SELECT event_type, actor FROM mission_events WHERE mission_id = ? "
            "ORDER BY created_at ASC",
            (mid,),
        ).fetchall()

    assert _ev(id_done) == [("assigned", "pipeline"), ("completed", "operator")]
    assert _ev(id_auto_abort) == [("assigned", "pipeline"), ("aborted", "sweeper")]
    assert _ev(id_man_abort) == [("assigned", "pipeline"), ("aborted", "operator")]
    assert _ev(id_ip_touched) == [
        ("assigned", "pipeline"),
        ("in_progress", "operator"),
        ("touched", "operator"),
    ]
    assert _ev(id_rejected) == [("rejected", "pipeline")]
    conn.close()

    # Re-running upgrade head must not duplicate events
    _run_alembic(pop_db, "upgrade", "head")
    conn = sqlite3.connect(pop_db)
    assert conn.execute("SELECT COUNT(*) FROM mission_events").fetchone()[0] == 10
    conn.close()

    # Downgrade removes mission_events and timeout_override_at
    _run_alembic(pop_db, "downgrade", "0004_in_progress_and_heartbeat")
    conn = sqlite3.connect(pop_db)
    tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    m_cols_after = {r[1] for r in conn.execute("PRAGMA table_info(missions)")}
    conn.close()
    assert "mission_events" not in tables
    assert "timeout_override_at" not in m_cols_after
