"""Tests for Alembic migration 0003_fleet_state_source (fresh and from 0002 populated)."""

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
        "S6_DATABASE_URL": f"sqlite+aiosqlite:///{db_file.as_posix()}",
    }
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"alembic upgrade {revision} failed: {res.stderr}"


def test_migration_0003_fresh_and_from_0002_populated(tmp_path: Path):
    # 1. Fresh upgrade to head
    fresh_db = tmp_path / "fresh.db"
    _run_alembic(fresh_db, "head")

    conn = sqlite3.connect(fresh_db)
    cols = {row[1]: row for row in conn.execute("PRAGMA table_info(fleet_state_processed)")}
    assert "source" in cols
    assert cols["source"][3] == 1  # NOT NULL
    conn.close()

    # 2. Upgrade 0002 -> 0003 on populated DB
    pop_db = tmp_path / "pop.db"
    _run_alembic(pop_db, "0002_fleet_sync")

    now_iso = datetime.now(UTC).isoformat()
    existing_id = uuid.uuid4().hex
    conn = sqlite3.connect(pop_db)
    conn.execute(
        "INSERT INTO fleet_state_processed (event_id, base_id, assigned_at, is_current, applied_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (existing_id, "base-delhi-01", now_iso, 1, now_iso),
    )
    conn.commit()
    conn.close()

    _run_alembic(pop_db, "head")

    conn = sqlite3.connect(pop_db)
    row = conn.execute(
        "SELECT source FROM fleet_state_processed WHERE event_id = ?", (existing_id,)
    ).fetchone()
    assert row is not None and row[0] == "event"

    # Default 'event' for new row omitting source
    default_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO fleet_state_processed (event_id, base_id, assigned_at, is_current, applied_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (default_id, "base-mumbai-01", now_iso, 1, now_iso),
    )
    # Explicit 'bootstrap' allowed
    boot_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO fleet_state_processed "
        "(event_id, base_id, assigned_at, is_current, source, applied_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (boot_id, "base-delhi-01", now_iso, 0, "bootstrap", now_iso),
    )
    conn.commit()

    def_row = conn.execute(
        "SELECT source FROM fleet_state_processed WHERE event_id = ?", (default_id,)
    ).fetchone()
    boot_row = conn.execute(
        "SELECT source FROM fleet_state_processed WHERE event_id = ?", (boot_id,)
    ).fetchone()
    conn.close()
    assert def_row[0] == "event"
    assert boot_row[0] == "bootstrap"
