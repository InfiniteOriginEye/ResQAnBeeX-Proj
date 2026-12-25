"""Seed the Monsoon Week 2024 operational demo scenario across all 7 ResQAnBeeX services.

Supports both PostgreSQL (docker-compose.s1.yml) and local SQLite (sqlite+aiosqlite:///...).

Usage:
    python scripts/seed_monsoon_week.py --dry-run
    python scripts/seed_monsoon_week.py --reset --yes
    python scripts/seed_monsoon_week.py
"""

import asyncio
import json
import math
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import click
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "scenarios" / "monsoon_week_2024" / "incidents.json"
NS = uuid.UUID("7f3d9a12-4c8b-4e91-b6a2-202400000026")

BASE_COORDS: dict[str, tuple[float, float]] = {
    "base-bengaluru-01": (12.9716, 77.5946),
    "base-chennai-01": (13.0827, 80.2707),
    "base-delhi-01": (28.6139, 77.2090),
    "base-hyderabad-01": (17.3850, 78.4867),
    "base-kolkata-01": (22.5726, 88.3639),
    "base-mumbai-01": (19.0760, 72.8777),
    "base-pune-01": (18.5204, 73.8567),
}


def _det_uuid(key: str) -> uuid.UUID:
    return uuid.uuid5(NS, key)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a))), 3)


def _geohash_stub(lat: float, lon: float) -> str:
    # Deterministic compact 7-char coordinate hash for display/indexing
    return f"g{int((lat + 90) * 100):04d}{int((lon + 180) * 100):04d}"[:8]


def _db_urls(docker: bool) -> dict[str, str]:
    host_map = {
        "s1": ("s1-postgres:5432", "localhost:15432", "s1"),
        "s9": ("s9-postgres:5432", "localhost:15433", "s9"),
        "s6": ("s6-postgres:5432", "localhost:15434", "s6"),
        "s3": ("s3-postgres:5432", "localhost:15435", "s3"),
        "s8": ("s8-postgres:5432", "localhost:15436", "s8"),
        "s10": ("s10-postgres:5432", "localhost:15437", "s10"),
        "s45": ("s4s5-postgres:5432", "localhost:15438", "s4s5"),
    }
    env_names = {
        "s1": "S1_DATABASE_URL",
        "s9": "S9_DATABASE_URL",
        "s6": "S6_DATABASE_URL",
        "s3": "S3_DATABASE_URL",
        "s8": "S8_DATABASE_URL",
        "s10": "S10_DATABASE_URL",
        "s45": "S45_DATABASE_URL",
    }
    urls: dict[str, str] = {}
    for svc, (dk, loc, db) in host_map.items():
        default = f"postgresql+asyncpg://resq:resq@{dk if docker else loc}/{db}"
        urls[svc] = os.getenv(env_names[svc], default)
    return urls


def _fmt_dt(url: str, dt: datetime | None) -> Any:
    if dt is None:
        return None
    if url.startswith("sqlite"):
        return dt.astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")
    return dt.astimezone(UTC)


def _fmt_uuid(url: str, uid: uuid.UUID) -> Any:
    return uid.hex if url.startswith("sqlite") else uid


def _fmt_json(val: Any) -> str:
    return json.dumps(val, separators=(",", ":"), default=str)


def _compute_occurred_at(now: datetime, days_ago: int, time_utc: str) -> datetime:
    hh, mm = (int(p) for p in time_utc.split(":", 1))
    base = now - timedelta(days=days_ago)
    ts = base.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if ts > now - timedelta(minutes=2):
        ts = now - timedelta(minutes=15)
    return ts


async def _exec_ignore_conflict(
    conn, url: str, table: str, cols: list[str], vals: dict[str, Any]
) -> bool:
    is_sqlite = url.startswith("sqlite")
    col_sql = ", ".join(cols)
    param_sql = ", ".join(f":{c}" for c in cols)
    if is_sqlite:
        stmt = f"INSERT OR IGNORE INTO {table} ({col_sql}) VALUES ({param_sql})"
    else:
        stmt = f"INSERT INTO {table} ({col_sql}) VALUES ({param_sql}) ON CONFLICT DO NOTHING"
    res = await conn.execute(text(stmt), vals)
    return (res.rowcount or 0) > 0


async def _reset_tables(engines: dict[str, AsyncEngine], urls: dict[str, str]) -> None:
    targets = [
        ("s8", ["notification_deliveries", "notification_dlq"]),
        (
            "s10",
            [
                "raw_events",
                "incident_rollups_hourly",
                "mission_rollups_daily",
                "triage_rollups_daily",
                "sla_snapshots",
            ],
        ),
        (
            "s3",
            ["missions", "drone_reservations", "mission_events", "swarm_outbox", "swarm_dlq"],
        ),
        ("s6", ["dispatch_decisions", "integration_outbox", "integration_dlq"]),
        ("s9", ["triage_results", "triage_outbox", "triage_dlq"]),
        ("s1", ["incident_outbox", "incident_dlq", "incidents"]),
        ("s45", ["telemetry_events", "mission_progress", "dispatch_orders"]),
    ]
    for svc, tables in targets:
        eng = engines[svc]
        is_sqlite = urls[svc].startswith("sqlite")
        async with eng.begin() as conn:
            for tbl in tables:
                if is_sqlite:
                    await conn.execute(text(f"DELETE FROM {tbl}"))
                else:
                    await conn.execute(text(f"TRUNCATE TABLE {tbl} CASCADE"))
            if svc == "s6":
                await conn.execute(text("UPDATE resource_inventory SET reserved_quantity = 0"))


async def _seed_all(data: dict[str, Any], docker: bool, reset: bool) -> dict[str, int]:
    urls = _db_urls(docker)
    engines = {svc: create_async_engine(url, future=True) for svc, url in urls.items()}
    counts = {
        "incidents": 0,
        "triage": 0,
        "dispatch": 0,
        "missions": 0,
        "raw_events": 0,
        "orders": 0,
        "dlq": 0,
        "skipped": 0,
    }
    try:
        if reset:
            await _reset_tables(engines, urls)
            click.echo("Reset transactional tables cleanly.")

        now = datetime.now(UTC)
        inc_lookup: dict[str, dict[str, Any]] = {}
        active_reserved: dict[tuple[str, str, str], int] = {}

        for inc in data["incidents"]:
            sid = inc["scenario_id"]
            base_id = inc["base_id"]
            base_lat, base_lon = BASE_COORDS[base_id]
            inc_lat, inc_lon = float(inc["latitude"]), float(inc["longitude"])
            dist_km = _haversine_km(inc_lat, inc_lon, base_lat, base_lon)

            occurred_at = _compute_occurred_at(now, int(inc["days_ago"]), inc["time_utc"])
            ingested_at = occurred_at + timedelta(seconds=2)
            triaged_at = ingested_at + timedelta(seconds=30)
            decided_at = triaged_at + timedelta(seconds=30)

            inc_id = _det_uuid(f"{sid}:incident")
            tri_id = _det_uuid(f"{sid}:triage")
            dec_id = _det_uuid(f"{sid}:dispatch")
            inc_lookup[sid] = {"inc_id": inc_id, "tri_id": tri_id, "dec_id": dec_id, "inc": inc}

            # 1. S1 Incident + published outbox
            inc_payload = {
                "id": str(inc_id),
                "source": inc["source"],
                "source_event_id": inc["source_event_id"],
                "channel": inc["channel"],
                "incident_type": inc["incident_type"],
                "severity": inc["severity"],
                "original_severity": inc["severity"],
                "title": inc["title"],
                "description": inc["description"],
                "latitude": inc_lat,
                "longitude": inc_lon,
                "geohash": _geohash_stub(inc_lat, inc_lon),
                "is_recent": inc["days_ago"] == 0,
                "metadata_json": inc["metadata_json"],
                "occurred_at": occurred_at.isoformat(),
                "ingested_at": ingested_at.isoformat(),
            }
            async with engines["s1"].begin() as conn:
                inserted = await _exec_ignore_conflict(
                    conn,
                    urls["s1"],
                    "incidents",
                    [
                        "id",
                        "source",
                        "source_event_id",
                        "channel",
                        "incident_type",
                        "severity",
                        "original_severity",
                        "title",
                        "description",
                        "latitude",
                        "longitude",
                        "geohash",
                        "is_recent",
                        "metadata_json",
                        "occurred_at",
                        "ingested_at",
                    ],
                    {
                        "id": _fmt_uuid(urls["s1"], inc_id),
                        "source": inc["source"],
                        "source_event_id": inc["source_event_id"],
                        "channel": inc["channel"],
                        "incident_type": inc["incident_type"],
                        "severity": inc["severity"],
                        "original_severity": inc["severity"],
                        "title": inc["title"],
                        "description": inc["description"],
                        "latitude": inc_lat,
                        "longitude": inc_lon,
                        "geohash": inc_payload["geohash"],
                        "is_recent": 1 if inc_payload["is_recent"] else 0 if urls["s1"].startswith("sqlite") else inc_payload["is_recent"],
                        "metadata_json": _fmt_json(inc["metadata_json"]),
                        "occurred_at": _fmt_dt(urls["s1"], occurred_at),
                        "ingested_at": _fmt_dt(urls["s1"], ingested_at),
                    },
                )
                if inserted:
                    counts["incidents"] += 1
                    await _exec_ignore_conflict(
                        conn,
                        urls["s1"],
                        "incident_outbox",
                        ["id", "incident_id", "payload", "attempts", "published_at", "created_at"],
                        {
                            "id": _fmt_uuid(urls["s1"], _det_uuid(f"{sid}:s1_outbox")),
                            "incident_id": _fmt_uuid(urls["s1"], inc_id),
                            "payload": _fmt_json(inc_payload),
                            "attempts": 1,
                            "published_at": _fmt_dt(urls["s1"], ingested_at + timedelta(seconds=1)),
                            "created_at": _fmt_dt(urls["s1"], ingested_at),
                        },
                    )
                else:
                    counts["skipped"] += 1

            # 2. S9 Triage result + published outbox
            tr = inc["expected_triage"]
            res_req = {"drones": 1, "personnel": 2, "equipment": ["medical_kit"]}
            tri_payload = {
                "id": str(tri_id),
                "incident_id": str(inc_id),
                "triage_level": tr["triage_level"],
                "response_tier": tr["response_tier"],
                "priority_score": int(tr["priority_score"]),
                "estimated_response_minutes": 15 if tr["triage_level"] == "CRITICAL" else 30,
                "resource_requirements": res_req,
                "suggested_assets": ["medical_kit", f"{tr['response_tier']}_unit"],
                "triage_method": tr["triage_method"],
                "rule_matched": inc["incident_type"],
                "ml_confidence": tr["ml_confidence"],
                "triaged_at": triaged_at.isoformat(),
            }
            async with engines["s9"].begin() as conn:
                ok = await _exec_ignore_conflict(
                    conn,
                    urls["s9"],
                    "triage_results",
                    [
                        "id",
                        "incident_id",
                        "triage_level",
                        "response_tier",
                        "priority_score",
                        "estimated_response_minutes",
                        "resource_requirements",
                        "suggested_assets",
                        "triage_method",
                        "rule_matched",
                        "ml_confidence",
                        "triaged_at",
                    ],
                    {
                        "id": _fmt_uuid(urls["s9"], tri_id),
                        "incident_id": _fmt_uuid(urls["s9"], inc_id),
                        "triage_level": tr["triage_level"],
                        "response_tier": tr["response_tier"],
                        "priority_score": int(tr["priority_score"]),
                        "estimated_response_minutes": tri_payload["estimated_response_minutes"],
                        "resource_requirements": _fmt_json(res_req),
                        "suggested_assets": _fmt_json(tri_payload["suggested_assets"]),
                        "triage_method": tr["triage_method"],
                        "rule_matched": inc["incident_type"],
                        "ml_confidence": tr["ml_confidence"],
                        "triaged_at": _fmt_dt(urls["s9"], triaged_at),
                    },
                )
                if ok:
                    counts["triage"] += 1
                    await _exec_ignore_conflict(
                        conn,
                        urls["s9"],
                        "triage_outbox",
                        ["id", "incident_id", "payload", "attempts", "published_at", "created_at"],
                        {
                            "id": _fmt_uuid(urls["s9"], _det_uuid(f"{sid}:s9_outbox")),
                            "incident_id": _fmt_uuid(urls["s9"], inc_id),
                            "payload": _fmt_json(tri_payload),
                            "attempts": 1,
                            "published_at": _fmt_dt(urls["s9"], triaged_at + timedelta(seconds=1)),
                            "created_at": _fmt_dt(urls["s9"], triaged_at),
                        },
                    )

            # 3. S6 Dispatch decision + published outbox
            dp = inc["expected_dispatch"]
            disp_topic = "dispatch.ready" if dp["decision"] == "ready" else "dispatch.blocked"
            hz_considered = (
                [r.split(":")[1] for r in dp["reasons"] if ":" in r] if dp["reasons"] else []
            )
            disp_payload = {
                "id": str(dec_id),
                "incident_id": str(inc_id),
                "triage_result_id": str(tri_id),
                "decision": dp["decision"],
                "reasons": dp["reasons"],
                "recommended_assets": {**res_req, "resource_ids": []},
                "nearest_base": base_id,
                "distance_km": dist_km,
                "hazards_considered": hz_considered,
                "decided_at": decided_at.isoformat(),
            }
            async with engines["s6"].begin() as conn:
                ok = await _exec_ignore_conflict(
                    conn,
                    urls["s6"],
                    "dispatch_decisions",
                    [
                        "id",
                        "incident_id",
                        "triage_result_id",
                        "decision",
                        "reasons",
                        "recommended_assets",
                        "nearest_base",
                        "distance_km",
                        "hazards_considered",
                        "decided_at",
                    ],
                    {
                        "id": _fmt_uuid(urls["s6"], dec_id),
                        "incident_id": _fmt_uuid(urls["s6"], inc_id),
                        "triage_result_id": _fmt_uuid(urls["s6"], tri_id),
                        "decision": dp["decision"],
                        "reasons": _fmt_json(dp["reasons"]),
                        "recommended_assets": _fmt_json(disp_payload["recommended_assets"]),
                        "nearest_base": base_id,
                        "distance_km": dist_km,
                        "hazards_considered": _fmt_json(hz_considered),
                        "decided_at": _fmt_dt(urls["s6"], decided_at),
                    },
                )
                if ok:
                    counts["dispatch"] += 1
                    await _exec_ignore_conflict(
                        conn,
                        urls["s6"],
                        "integration_outbox",
                        [
                            "id",
                            "dispatch_decision_id",
                            "incident_id",
                            "topic",
                            "payload",
                            "attempts",
                            "published_at",
                            "created_at",
                        ],
                        {
                            "id": _fmt_uuid(urls["s6"], _det_uuid(f"{sid}:s6_outbox")),
                            "dispatch_decision_id": _fmt_uuid(urls["s6"], dec_id),
                            "incident_id": _fmt_uuid(urls["s6"], inc_id),
                            "topic": disp_topic,
                            "payload": _fmt_json(disp_payload),
                            "attempts": 1,
                            "published_at": _fmt_dt(urls["s6"], decided_at + timedelta(seconds=1)),
                            "created_at": _fmt_dt(urls["s6"], decided_at),
                        },
                    )

            # 4. S10 raw_events for S1/S9/S6
            raw_batch = [
                ("incidents.created", inc_id, ingested_at, inc_payload),
                ("triage.completed", tri_id, triaged_at, tri_payload),
                (disp_topic, dec_id, decided_at, disp_payload),
            ]

            # 5. S3 Missions, reservations, mission_events + S4/S5 orders
            for m_idx, mspec in enumerate(inc.get("expected_missions") or []):
                mission_id = _det_uuid(f"{sid}:mission:{m_idx}")
                # Unique dispatch_decision_id per mission row
                m_dec_id = dec_id if m_idx == 0 else _det_uuid(f"{sid}:dispatch:{m_idx}")
                status = mspec["status"]
                assigned_at = decided_at + timedelta(seconds=60 + mspec["assigned_hours_after"] * 3600)
                in_progress_at = (
                    assigned_at + timedelta(seconds=30) if status in ("in_progress", "completed") else None
                )
                completed_at = (
                    assigned_at + timedelta(hours=mspec["completed_hours_after"])
                    if status == "completed"
                    else None
                )
                last_touched_at = (
                    now - timedelta(hours=mspec.get("touched_hours_ago", 1))
                    if status == "in_progress"
                    else in_progress_at
                )
                subtype = mspec["drone_subtype"]
                indices = list(mspec["drone_indices"])
                assignments = [
                    {
                        "unit_id": f"{base_id}:drone:{subtype}:{idx:04d}",
                        "unit_type": "drone",
                        "unit_subtype": subtype,
                        "unit_index": idx,
                        "eta_seconds": max(60, int(round(dist_km * 100))),
                    }
                    for idx in indices
                ]
                waypoints = [
                    {"sequence": 1, "latitude": base_lat, "longitude": base_lon, "label": "base", "eta_seconds": 0},
                    {"sequence": 2, "latitude": inc_lat, "longitude": inc_lon, "label": "incident", "eta_seconds": assignments[0]["eta_seconds"]},
                ]

                async with engines["s3"].begin() as conn:
                    ok = await _exec_ignore_conflict(
                        conn,
                        urls["s3"],
                        "missions",
                        [
                            "id",
                            "dispatch_decision_id",
                            "incident_id",
                            "triage_result_id",
                            "status",
                            "nearest_base",
                            "waypoints",
                            "assignments",
                            "estimated_arrival_seconds",
                            "assigned_at",
                            "in_progress_at",
                            "last_touched_at",
                            "completed_at",
                            "completion_reason",
                            "created_at",
                        ],
                        {
                            "id": _fmt_uuid(urls["s3"], mission_id),
                            "dispatch_decision_id": _fmt_uuid(urls["s3"], m_dec_id),
                            "incident_id": _fmt_uuid(urls["s3"], inc_id),
                            "triage_result_id": _fmt_uuid(urls["s3"], tri_id),
                            "status": status,
                            "nearest_base": base_id,
                            "waypoints": _fmt_json(waypoints),
                            "assignments": _fmt_json(assignments),
                            "estimated_arrival_seconds": assignments[0]["eta_seconds"],
                            "assigned_at": _fmt_dt(urls["s3"], assigned_at),
                            "in_progress_at": _fmt_dt(urls["s3"], in_progress_at),
                            "last_touched_at": _fmt_dt(urls["s3"], last_touched_at),
                            "completed_at": _fmt_dt(urls["s3"], completed_at),
                            "completion_reason": "drones_arrived" if status == "completed" else None,
                            "created_at": _fmt_dt(urls["s3"], assigned_at),
                        },
                    )
                    if ok:
                        counts["missions"] += 1
                        res_status = "released" if status == "completed" else "reserved"
                        for idx in indices:
                            await _exec_ignore_conflict(
                                conn,
                                urls["s3"],
                                "drone_reservations",
                                [
                                    "id",
                                    "mission_id",
                                    "base_id",
                                    "unit_type",
                                    "unit_subtype",
                                    "unit_index",
                                    "status",
                                    "reserved_at",
                                    "released_at",
                                ],
                                {
                                    "id": _fmt_uuid(urls["s3"], _det_uuid(f"{sid}:res:{m_idx}:{idx}")),
                                    "mission_id": _fmt_uuid(urls["s3"], mission_id),
                                    "base_id": base_id,
                                    "unit_type": "drone",
                                    "unit_subtype": subtype,
                                    "unit_index": idx,
                                    "status": res_status,
                                    "reserved_at": _fmt_dt(urls["s3"], assigned_at),
                                    "released_at": _fmt_dt(urls["s3"], completed_at),
                                },
                            )
                            if res_status == "reserved":
                                k = (base_id, "drone", subtype)
                                active_reserved[k] = active_reserved.get(k, 0) + 1

                        # Mission audit timeline events (INC-01 mission 0 has 5 events)
                        ev_list = [("assigned", "pipeline", assigned_at, {})]
                        if in_progress_at:
                            ev_list.append(("in_progress", "operator", in_progress_at, {}))
                        if sid == "MW24-INC-01" and m_idx == 0:
                            for t_i in range(1, 3):
                                ev_list.append(("touched", "operator", in_progress_at + timedelta(minutes=30 * t_i), {"note": "heartbeat"}))
                        if completed_at:
                            ev_list.append(("completed", "operator", completed_at, {"completion_reason": "drones_arrived"}))
                        for e_idx, (etype, actor, ets, edata) in enumerate(ev_list):
                            await _exec_ignore_conflict(
                                conn,
                                urls["s3"],
                                "mission_events",
                                ["id", "mission_id", "event_type", "actor", "event_data", "created_at"],
                                {
                                    "id": _fmt_uuid(urls["s3"], _det_uuid(f"{sid}:mev:{m_idx}:{e_idx}")),
                                    "mission_id": _fmt_uuid(urls["s3"], mission_id),
                                    "event_type": etype,
                                    "actor": actor,
                                    "event_data": _fmt_json(edata),
                                    "created_at": _fmt_dt(urls["s3"], ets),
                                },
                            )

                m_assigned_payload = {
                    "id": str(mission_id),
                    "incident_id": str(inc_id),
                    "nearest_base": base_id,
                    "status": "assigned",
                    "assigned_at": assigned_at.isoformat(),
                }
                raw_batch.append(("mission.assigned", mission_id, assigned_at, m_assigned_payload))
                if status == "in_progress" and in_progress_at:
                    raw_batch.append(
                        (
                            "mission.started",
                            mission_id,
                            in_progress_at,
                            {"id": str(mission_id), "incident_id": str(inc_id), "nearest_base": base_id, "status": "in_progress", "in_progress_at": in_progress_at.isoformat()},
                        )
                    )
                if status == "completed" and completed_at:
                    raw_batch.append(
                        (
                            "mission.completed",
                            mission_id,
                            completed_at,
                            {"id": str(mission_id), "incident_id": str(inc_id), "nearest_base": base_id, "status": "completed", "completed_at": completed_at.isoformat()},
                        )
                    )

                # S4/S5 dispatch_orders for in_progress & completed missions
                if status in ("in_progress", "completed"):
                    drone_ids = [a["unit_id"] for a in assignments]
                    order_id = _det_uuid(f"{sid}:order:{m_idx}")
                    async with engines["s45"].begin() as conn:
                        ok = await _exec_ignore_conflict(
                            conn,
                            urls["s45"],
                            "dispatch_orders",
                            ["id", "mission_id", "drone_ids", "status", "created_at", "dispatched_at", "completed_at"],
                            {
                                "id": _fmt_uuid(urls["s45"], order_id),
                                "mission_id": _fmt_uuid(urls["s45"], mission_id),
                                "drone_ids": _fmt_json(drone_ids),
                                "status": "completed" if status == "completed" else "in_flight",
                                "created_at": _fmt_dt(urls["s45"], in_progress_at),
                                "dispatched_at": _fmt_dt(urls["s45"], in_progress_at),
                                "completed_at": _fmt_dt(urls["s45"], completed_at),
                            },
                        )
                        if ok:
                            counts["orders"] += 1
                            await _exec_ignore_conflict(
                                conn,
                                urls["s45"],
                                "mission_progress",
                                [
                                    "mission_id",
                                    "dispatch_order_id",
                                    "drones_expected",
                                    "drones_arrived",
                                    "drones_lost",
                                    "pct_complete",
                                    "current_eta_seconds",
                                    "drone_states",
                                    "last_updated_at",
                                ],
                                {
                                    "mission_id": _fmt_uuid(urls["s45"], mission_id),
                                    "dispatch_order_id": _fmt_uuid(urls["s45"], order_id),
                                    "drones_expected": len(drone_ids),
                                    "drones_arrived": len(drone_ids) if status == "completed" else 0,
                                    "drones_lost": 0,
                                    "pct_complete": 100.0 if status == "completed" else 40.0,
                                    "current_eta_seconds": 0 if status == "completed" else 240,
                                    "drone_states": _fmt_json({d: {"status": "arrived" if status == "completed" else "flying", "battery_pct": 72.0} for d in drone_ids}),
                                    "last_updated_at": _fmt_dt(urls["s45"], completed_at or last_touched_at or now),
                                },
                            )

            # Flush raw_events batch to S10
            async with engines["s10"].begin() as conn:
                for etype, eid, occ, payload in raw_batch:
                    ok = await _exec_ignore_conflict(
                        conn,
                        urls["s10"],
                        "raw_events",
                        ["id", "event_type", "event_id", "occurred_at", "received_at", "payload"],
                        {
                            "id": _fmt_uuid(urls["s10"], _det_uuid(f"raw:{etype}:{eid}")),
                            "event_type": etype,
                            "event_id": _fmt_uuid(urls["s10"], eid),
                            "occurred_at": _fmt_dt(urls["s10"], occ),
                            "received_at": _fmt_dt(urls["s10"], occ + timedelta(seconds=1)),
                            "payload": _fmt_json(payload),
                        },
                    )
                    if ok:
                        counts["raw_events"] += 1

        # Sync active reserved counts to S6 resource_inventory
        if active_reserved:
            async with engines["s6"].begin() as conn:
                for (b_id, r_type, r_sub), qty in active_reserved.items():
                    await conn.execute(
                        text(
                            "UPDATE resource_inventory SET reserved_quantity = :q "
                            "WHERE base_id = :b AND resource_type = :t AND resource_subtype = :s"
                        ),
                        {"q": qty, "b": b_id, "t": r_type, "s": r_sub},
                    )

        # 6. Insert 3 DLQ entries (S1, S9, S6)
        for dlq in data.get("dlq_entries") or []:
            svc = dlq["service"]
            ref = inc_lookup[dlq["scenario_ref"]]
            failed_at = _compute_occurred_at(now, int(dlq["days_ago"]), dlq["time_utc"])
            dlq_id = _det_uuid(f"dlq:{svc}:{dlq['scenario_ref']}")
            async with engines[svc].begin() as conn:
                if svc == "s1":
                    ok = await _exec_ignore_conflict(
                        conn,
                        urls[svc],
                        "incident_dlq",
                        ["id", "incident_id", "payload", "attempts", "last_error", "created_at", "failed_at"],
                        {
                            "id": _fmt_uuid(urls[svc], dlq_id),
                            "incident_id": _fmt_uuid(urls[svc], ref["inc_id"]),
                            "payload": _fmt_json({"id": str(ref["inc_id"]), "scenario_ref": dlq["scenario_ref"]}),
                            "attempts": dlq["attempts"],
                            "last_error": dlq["error"],
                            "created_at": _fmt_dt(urls[svc], failed_at - timedelta(minutes=5)),
                            "failed_at": _fmt_dt(urls[svc], failed_at),
                        },
                    )
                elif svc == "s9":
                    ok = await _exec_ignore_conflict(
                        conn,
                        urls[svc],
                        "triage_dlq",
                        ["id", "incident_id", "payload", "attempts", "last_error", "created_at", "failed_at"],
                        {
                            "id": _fmt_uuid(urls[svc], dlq_id),
                            "incident_id": _fmt_uuid(urls[svc], ref["inc_id"]),
                            "payload": _fmt_json({"id": str(ref["tri_id"]), "incident_id": str(ref["inc_id"])}),
                            "attempts": dlq["attempts"],
                            "last_error": dlq["error"],
                            "created_at": _fmt_dt(urls[svc], failed_at - timedelta(minutes=2)),
                            "failed_at": _fmt_dt(urls[svc], failed_at),
                        },
                    )
                else:
                    ok = await _exec_ignore_conflict(
                        conn,
                        urls[svc],
                        "integration_dlq",
                        [
                            "id",
                            "dispatch_decision_id",
                            "incident_id",
                            "topic",
                            "payload",
                            "attempts",
                            "last_error",
                            "created_at",
                            "failed_at",
                        ],
                        {
                            "id": _fmt_uuid(urls[svc], dlq_id),
                            "dispatch_decision_id": _fmt_uuid(urls[svc], ref["dec_id"]),
                            "incident_id": _fmt_uuid(urls[svc], ref["inc_id"]),
                            "topic": "dispatch.blocked",
                            "payload": _fmt_json({"id": str(ref["dec_id"]), "incident_id": str(ref["inc_id"])}),
                            "attempts": dlq["attempts"],
                            "last_error": dlq["error"],
                            "created_at": _fmt_dt(urls[svc], failed_at - timedelta(minutes=5)),
                            "failed_at": _fmt_dt(urls[svc], failed_at),
                        },
                    )
                if ok:
                    counts["dlq"] += 1
    finally:
        for eng in engines.values():
            await eng.dispose()

    # Trigger S10 rollup refresh & S6 config drift check via HTTP if running
    s10_url = os.getenv("S10_URL", "http://localhost:18010").rstrip("/")
    s10_key = os.getenv("S10_API_KEY", "dev-key-change-me")
    s6_url = os.getenv("S6_URL", "http://localhost:18006").rstrip("/")
    s6_key = os.getenv("S6_API_KEY", "dev-key-change-me")
    with httpx.Client(timeout=10.0) as client:
        try:
            r = client.post(f"{s10_url}/api/v1/admin/rollup/refresh", headers={"X-API-Key": s10_key})
            click.echo(f"S10 rollup refresh: HTTP {r.status_code} {r.text}")
        except httpx.HTTPError as exc:
            click.echo(f"NOTE: S10 rollup refresh skipped ({exc})")
        try:
            r = client.post(f"{s6_url}/api/v1/admin/config-drift/check", headers={"X-API-Key": s6_key})
            click.echo(f"S6 config-drift check: HTTP {r.status_code}")
        except httpx.HTTPError as exc:
            click.echo(f"NOTE: S6 config-drift check skipped ({exc})")

    return counts


@click.command()
@click.option("--reset", is_flag=True, help="Truncate/clear transactional tables before seeding")
@click.option("--yes", is_flag=True, help="Confirm --reset non-interactively")
@click.option("--dry-run", is_flag=True, help="Print what would be seeded without DB writes")
@click.option("--docker", is_flag=True, help="Use Docker service hostnames for DB defaults")
@click.option("--skip-verify", is_flag=True, help="Skip verification script at the end")
def main(reset: bool, yes: bool, dry_run: bool, docker: bool, skip_verify: bool) -> None:
    data = json.loads(SCENARIO_PATH.read_text(encoding="utf-8"))
    total_missions = sum(len(i.get("expected_missions") or []) for i in data["incidents"])
    blocked = sum(1 for i in data["incidents"] if i["expected_dispatch"]["decision"] == "blocked")
    if dry_run:
        click.echo(f"DRY RUN — scenario={data['scenario']} incidents={len(data['incidents'])} ready={len(data['incidents'])-blocked} blocked={blocked} missions={total_missions} dlq={len(data.get('dlq_entries') or [])}")
        for inc in data["incidents"]:
            m_cnt = len(inc.get("expected_missions") or [])
            click.echo(f"  {inc['scenario_id']} | {inc['city']:9s} | {inc['incident_type']:21s} | {inc['severity']:6s} | {inc['expected_dispatch']['decision']:7s} | missions={m_cnt}")
        return

    if reset and not yes:
        click.confirm("This will clear transactional tables across S1/S9/S6/S3/S8/S10/S4S5. Continue?", abort=True)

    counts = asyncio.run(_seed_all(data, docker=docker, reset=reset))
    click.echo(f"SEED COMPLETE: {counts}")
    if counts["incidents"] == 0 and counts["skipped"] == len(data["incidents"]):
        click.echo("All scenario records were already seeded (idempotent no-op).")

    if not skip_verify:
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_monsoon_week.py")], check=False)


if __name__ == "__main__":
    main()
