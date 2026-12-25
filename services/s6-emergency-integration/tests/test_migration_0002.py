"""Tests for S6 Alembic migration 0002_fleet_sync (reserved_quantity + partial unique index)."""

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


def test_migration_0002_fresh_and_from_0001_populated(tmp_path: Path):
    db_file = tmp_path / "m2_upgrade.db"
    _run_alembic(db_file, "0001_initial")

    now = datetime.now(UTC).isoformat()
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        INSERT INTO resource_inventory
          (id, base_id, base_name, latitude, longitude, resource_type, resource_subtype,
           quantity, availability, created_at, updated_at)
        VALUES (?, 'base-delhi-01', 'Delhi', 28.6139, 77.2090, 'drone', 'quadcopter',
                10, 'available', ?, ?)
        """,
        (uuid.uuid4().hex, now, now),
    )
    conn.commit()
    conn.close()

    _run_alembic(db_file, "head")

    conn = sqlite3.connect(db_file)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(resource_inventory)").fetchall()]
    assert "reserved_quantity" in cols
    qty_row = conn.execute(
        "SELECT reserved_quantity FROM resource_inventory WHERE base_id='base-delhi-01'"
    ).fetchone()
    assert qty_row is not None and qty_row[0] == 0

    fs_cols = [r[1] for r in conn.execute("PRAGMA table_info(fleet_state_processed)").fetchall()]
    assert {"event_id", "base_id", "assigned_at", "is_current", "applied_at"}.issubset(fs_cols)

    idx_row = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' AND name='uq_current_fleet_state'"
    ).fetchone()
    conn.close()
    assert idx_row is not None
    assert "WHERE is_current = 1" in idx_row[1]
