"""Tests for S3 Alembic migration 0003_mission_lifecycle."""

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


def test_migration_0003_adds_nullable_lifecycle_columns_on_populated_db(tmp_path: Path):
    db_file = tmp_path / "m3_upgrade.db"
    _run_alembic(db_file, "0002_outbox_partition_key")

    now = datetime.now(UTC).isoformat()
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        INSERT INTO missions
          (id, dispatch_decision_id, incident_id, triage_result_id, status, created_at)
        VALUES (?, ?, ?, ?, 'assigned', ?)
        """,
        (uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex, now),
    )
    conn.commit()
    conn.close()

    _run_alembic(db_file, "head")

    conn = sqlite3.connect(db_file)
    info = {r[1]: r[2] for r in conn.execute("PRAGMA table_info(missions)").fetchall()}
    for col in ("completed_at", "aborted_at", "completion_reason", "abort_reason"):
        assert col in info
    assert "200" in info["completion_reason"]
    assert "200" in info["abort_reason"]

    row = conn.execute(
        "SELECT completed_at, aborted_at, completion_reason, abort_reason FROM missions"
    ).fetchone()
    conn.close()
    assert row == (None, None, None, None)
