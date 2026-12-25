"""Tests verifying migration 0002 adds and drops nullable ml_confidence on triage_results."""

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

from app.config import SERVICE_ROOT


def _load_0002():
    path = SERVICE_ROOT / "alembic" / "versions" / "0002_ml_confidence.py"
    spec = importlib.util.spec_from_file_location("mig_0002", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_0002_upgrade_and_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "mig0002.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    mig = _load_0002()

    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE triage_results ("
                "id TEXT PRIMARY KEY, "
                "incident_id TEXT NOT NULL, "
                "triage_level TEXT NOT NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO triage_results (id, incident_id, triage_level) "
                "VALUES ('1', '2', 'HIGH')"
            )
        )
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mig.upgrade()

    cols = {c["name"]: c for c in inspect(engine).get_columns("triage_results")}
    assert "ml_confidence" in cols
    assert cols["ml_confidence"]["nullable"] is True

    with engine.connect() as conn:
        val = conn.execute(text("SELECT ml_confidence FROM triage_results WHERE id='1'")).scalar()
    assert val is None

    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mig.downgrade()

    cols_after = {c["name"] for c in inspect(engine).get_columns("triage_results")}
    assert "ml_confidence" not in cols_after
    engine.dispose()
