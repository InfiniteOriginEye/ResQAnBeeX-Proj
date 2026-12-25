"""Tests for Alembic migration 0004_in_progress_and_heartbeat."""

import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.config import SERVICE_ROOT


def _run_alembic(db_file: Path, revision: str) -> None:
    env = {
        **os.environ,
        "S3_DATABASE_URL": f"sqlite+aiosqlite:///{db_file.as_posix()}",
    }
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"alembic upgrade {revision} failed: {res.stderr}"


def test_migration_0004_fresh_and_from_0003_populated(tmp_path: Path):
    fresh_db = tmp_path / "fresh_m4.db"
    _run_alembic(fresh_db, "head")

    conn = sqlite3.connect(fresh_db)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(missions)")}
    assert {"in_progress_at", "last_touched_at"}.issubset(cols)
    idx_row = conn.execute(
        "SELECT name, sql FROM sqlite_master "
        "WHERE type='index' AND name='idx_missions_in_progress_last_touched'"
    ).fetchone()
    conn.close()
    assert idx_row is not None
    assert "WHERE status = 'in_progress'" in idx_row[1]

    pop_db = tmp_path / "pop_m4.db"
    _run_alembic(pop_db, "0003_mission_lifecycle")
    now_iso = datetime.now(UTC).isoformat()
    mid = uuid.uuid4().hex
    conn = sqlite3.connect(pop_db)
    conn.execute(
        "INSERT INTO missions "
        "(id, dispatch_decision_id, incident_id, triage_result_id, status, created_at) "
        "VALUES (?, ?, ?, ?, 'assigned', ?)",
        (mid, uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex, now_iso),
    )
    conn.commit()
    conn.close()

    _run_alembic(pop_db, "head")
    conn = sqlite3.connect(pop_db)
    row = conn.execute(
        "SELECT in_progress_at, last_touched_at FROM missions WHERE id = ?", (mid,)
    ).fetchone()
    conn.close()
    assert row == (None, None)
