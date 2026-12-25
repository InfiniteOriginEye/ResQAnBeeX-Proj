"""Create mission_events audit table, add missions.timeout_override_at, and backfill events.

Revision ID: 0005_mission_events_and_override
Revises: 0004_in_progress_and_heartbeat
Create Date: 2026-12-25

Note: Backfilled events are deleted on downgrade.
"""

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "0005_mission_events_and_override"
down_revision: str | None = "0004_in_progress_and_heartbeat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _coerce_ts(value, fallback):
    if value is None:
        return fallback
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value


def _backfill_mission_events(bind) -> None:
    """Best-effort batched backfill; skipped if mission_events already contains rows."""
    existing_count = bind.execute(sa.text("SELECT COUNT(*) FROM mission_events")).scalar() or 0
    if int(existing_count) > 0:
        return

    now = datetime.now(UTC)
    offset = 0
    batch_size = 100

    insert_stmt = sa.text(
        "INSERT INTO mission_events (id, mission_id, event_type, actor, event_data, created_at) "
        "VALUES (:id, :mission_id, :event_type, :actor, :event_data, :created_at)"
    )

    while True:
        rows = (
            bind.execute(
                sa.text(
                    "SELECT id, dispatch_decision_id, nearest_base, status, outcome_reason, "
                    "assigned_at, rejected_at, in_progress_at, last_touched_at, "
                    "completed_at, aborted_at, completion_reason, abort_reason, created_at "
                    "FROM missions ORDER BY created_at ASC LIMIT :limit OFFSET :offset"
                ),
                {"limit": batch_size, "offset": offset},
            )
            .mappings()
            .all()
        )
        if not rows:
            break

        for row in rows:
            mid = row["id"]
            fallback_ts = _coerce_ts(row["created_at"], now)
            to_insert: list[dict] = []

            if row["status"] == "rejected" or row["rejected_at"] is not None:
                rej_ts = _coerce_ts(row["rejected_at"] or row["assigned_at"], fallback_ts)
                to_insert.append(
                    {
                        "id": str(uuid.uuid4()) if bind.dialect.name == "sqlite" else uuid.uuid4(),
                        "mission_id": mid,
                        "event_type": "rejected",
                        "actor": "pipeline",
                        "event_data": json.dumps(
                            {
                                "dispatch_decision_id": str(row["dispatch_decision_id"]),
                                "outcome_reason": row["outcome_reason"]
                                or "insufficient_fleet_capacity",
                            }
                        ),
                        "created_at": rej_ts,
                    }
                )
            else:
                asg_ts = _coerce_ts(row["assigned_at"], fallback_ts)
                to_insert.append(
                    {
                        "id": str(uuid.uuid4()) if bind.dialect.name == "sqlite" else uuid.uuid4(),
                        "mission_id": mid,
                        "event_type": "assigned",
                        "actor": "pipeline",
                        "event_data": json.dumps(
                            {
                                "dispatch_decision_id": str(row["dispatch_decision_id"]),
                                "nearest_base": row["nearest_base"] or "",
                            }
                        ),
                        "created_at": asg_ts,
                    }
                )

            if row["in_progress_at"] is not None:
                ip_ts = _coerce_ts(row["in_progress_at"], fallback_ts)
                to_insert.append(
                    {
                        "id": str(uuid.uuid4()) if bind.dialect.name == "sqlite" else uuid.uuid4(),
                        "mission_id": mid,
                        "event_type": "in_progress",
                        "actor": "operator",
                        "event_data": json.dumps({"note": None}),
                        "created_at": ip_ts,
                    }
                )

            if (
                row["last_touched_at"] is not None
                and row["last_touched_at"] != row["in_progress_at"]
            ):
                t_ts = _coerce_ts(row["last_touched_at"], fallback_ts)
                to_insert.append(
                    {
                        "id": str(uuid.uuid4()) if bind.dialect.name == "sqlite" else uuid.uuid4(),
                        "mission_id": mid,
                        "event_type": "touched",
                        "actor": "operator",
                        "event_data": json.dumps({"note": None}),
                        "created_at": t_ts,
                    }
                )

            if row["completed_at"] is not None:
                c_ts = _coerce_ts(row["completed_at"], fallback_ts)
                to_insert.append(
                    {
                        "id": str(uuid.uuid4()) if bind.dialect.name == "sqlite" else uuid.uuid4(),
                        "mission_id": mid,
                        "event_type": "completed",
                        "actor": "operator",
                        "event_data": json.dumps(
                            {"completion_reason": row["completion_reason"] or "unspecified"}
                        ),
                        "created_at": c_ts,
                    }
                )

            if row["aborted_at"] is not None:
                ab_reason = row["abort_reason"] or "unspecified"
                ab_actor = "sweeper" if str(ab_reason).startswith("auto_timeout_") else "operator"
                a_ts = _coerce_ts(row["aborted_at"], fallback_ts)
                to_insert.append(
                    {
                        "id": str(uuid.uuid4()) if bind.dialect.name == "sqlite" else uuid.uuid4(),
                        "mission_id": mid,
                        "event_type": "aborted",
                        "actor": ab_actor,
                        "event_data": json.dumps({"abort_reason": ab_reason}),
                        "created_at": a_ts,
                    }
                )

            # In SQLite UUID columns are stored as 32-char hex without hyphens.
            if bind.dialect.name == "sqlite":
                for rec in to_insert:
                    rec["id"] = uuid.UUID(str(rec["id"])).hex

            for rec in to_insert:
                bind.execute(insert_stmt, rec)

        offset += len(rows)


def upgrade() -> None:
    op.create_table(
        "mission_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("mission_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("actor", sa.String(length=16), nullable=False),
        sa.Column("event_data", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_mission_events_mission_created",
        "mission_events",
        ["mission_id", "created_at"],
    )
    op.create_index("idx_mission_events_type", "mission_events", ["event_type"])
    op.create_index("idx_mission_events_actor", "mission_events", ["actor"])

    op.add_column(
        "missions",
        sa.Column("timeout_override_at", sa.DateTime(timezone=True), nullable=True),
    )

    _backfill_mission_events(op.get_bind())


def downgrade() -> None:
    op.drop_column("missions", "timeout_override_at")
    op.drop_index("idx_mission_events_actor", table_name="mission_events")
    op.drop_index("idx_mission_events_type", table_name="mission_events")
    op.drop_index("idx_mission_events_mission_created", table_name="mission_events")
    op.drop_table("mission_events")
