"""Tests for S6 bootstrap_once and bootstrap_loop reconciliation behavior (Phase 11)."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.clients.s1_client import FetchFailed
from app.config import Settings
from app.fleet_sync import (
    bootstrap_loop,
    bootstrap_once,
    get_bootstrap_status,
    reset_bootstrap_state,
)
from app.models import FleetStateProcessed, Resource
from app.schemas import S3FleetStateResponse, S3FleetStateSnapshot
from tests.conftest import FakeS3Client


def _sync_settings(**overrides) -> Settings:
    defaults = {
        "S6_FLEET_SYNC_ENABLED": True,
        "S6_FLEET_SYNC_INTERVAL_SECONDS": 300,
    }
    defaults.update(overrides)
    return Settings(**defaults)


async def test_bootstrap_once_applies_two_bases_with_source_bootstrap(seeded_factory):
    reset_bootstrap_state()
    snap_ts = datetime.now(UTC)
    resp = S3FleetStateResponse(
        snapshot_at=snap_ts,
        bases=[
            S3FleetStateSnapshot(
                base_id="base-delhi-01",
                reserved_by_subtype={"drone:quadcopter": 3, "personnel:medic": 4},
            ),
            S3FleetStateSnapshot(
                base_id="base-mumbai-01",
                reserved_by_subtype={"drone:quadcopter": 2},
            ),
        ],
    )
    applied, skipped = await bootstrap_once(FakeS3Client(resp), seeded_factory)
    assert (applied, skipped) == (2, 0)

    async with seeded_factory() as session:
        rows = list((await session.scalars(select(FleetStateProcessed))).all())
        assert len(rows) == 2
        assert all(r.source == "bootstrap" and r.is_current for r in rows)

        delhi_quad = await session.scalar(
            select(Resource).where(
                Resource.base_id == "base-delhi-01",
                Resource.resource_type == "drone",
                Resource.resource_subtype == "quadcopter",
            )
        )
        mumbai_quad = await session.scalar(
            select(Resource).where(
                Resource.base_id == "base-mumbai-01",
                Resource.resource_type == "drone",
                Resource.resource_subtype == "quadcopter",
            )
        )
    assert delhi_quad.reserved_quantity == 3
    assert mumbai_quad.reserved_quantity == 2


async def test_bootstrap_once_empty_bases_returns_zero(seeded_factory):
    resp = S3FleetStateResponse(snapshot_at=datetime.now(UTC), bases=[])
    applied, skipped = await bootstrap_once(FakeS3Client(resp), seeded_factory)
    assert (applied, skipped) == (0, 0)
    async with seeded_factory() as session:
        cnt = await session.scalar(select(func.count(FleetStateProcessed.event_id)))
        assert int(cnt or 0) == 0


async def test_bootstrap_once_fetch_failed_makes_no_db_changes(seeded_factory):
    with pytest.raises(FetchFailed):
        await bootstrap_once(FakeS3Client(fail_times=1), seeded_factory)
    async with seeded_factory() as session:
        cnt = await session.scalar(select(func.count(FleetStateProcessed.event_id)))
        assert int(cnt or 0) == 0


async def test_bootstrap_once_idempotent_same_snapshot_at(seeded_factory):
    snap_ts = datetime.now(UTC)
    resp = S3FleetStateResponse(
        snapshot_at=snap_ts,
        bases=[
            S3FleetStateSnapshot(
                base_id="base-delhi-01",
                reserved_by_subtype={"drone:quadcopter": 1},
            ),
            S3FleetStateSnapshot(
                base_id="base-mumbai-01",
                reserved_by_subtype={"drone:quadcopter": 2},
            ),
        ],
    )
    client = FakeS3Client(resp)
    assert await bootstrap_once(client, seeded_factory) == (2, 0)
    assert await bootstrap_once(client, seeded_factory) == (0, 2)
    async with seeded_factory() as session:
        cnt = await session.scalar(select(func.count(FleetStateProcessed.event_id)))
        assert int(cnt or 0) == 2


async def test_bootstrap_once_partial_base_failure_continues(seeded_factory, monkeypatch):
    import app.fleet_sync as fs_mod

    orig_apply = fs_mod.apply_bootstrap_snapshot

    async def _flaky_apply(snapshot, snapshot_at, session):
        if snapshot.base_id == "base-delhi-01":
            raise RuntimeError("simulated base failure")
        return await orig_apply(snapshot, snapshot_at, session)

    monkeypatch.setattr(fs_mod, "apply_bootstrap_snapshot", _flaky_apply)
    resp = S3FleetStateResponse(
        snapshot_at=datetime.now(UTC),
        bases=[
            S3FleetStateSnapshot(
                base_id="base-delhi-01",
                reserved_by_subtype={"drone:quadcopter": 1},
            ),
            S3FleetStateSnapshot(
                base_id="base-mumbai-01",
                reserved_by_subtype={"drone:quadcopter": 4},
            ),
        ],
    )
    applied, skipped = await bootstrap_once(FakeS3Client(resp), seeded_factory)
    assert (applied, skipped) == (1, 0)


async def test_bootstrap_loop_retries_then_reconciles_without_resetting_completed(
    seeded_factory,
    monkeypatch,
):
    reset_bootstrap_state()
    settings = _sync_settings(S6_FLEET_SYNC_INTERVAL_SECONDS=10)
    sleep_delays: list[float] = []
    ready = asyncio.Event()

    t0 = datetime.now(UTC)
    resp = S3FleetStateResponse(
        snapshot_at=t0,
        bases=[
            S3FleetStateSnapshot(
                base_id="base-delhi-01",
                reserved_by_subtype={"drone:quadcopter": 2},
            )
        ],
    )
    client = FakeS3Client(resp, fail_times=2)

    orig_sleep = asyncio.sleep
    reconcile_calls = 0

    async def _fake_sleep(delay: float):
        nonlocal reconcile_calls
        sleep_delays.append(delay)
        if ready.is_set():
            reconcile_calls += 1
            if reconcile_calls == 1:
                # Force a reconciliation failure; completed must remain True.
                client.raise_exc = FetchFailed("reconcile transient failure")
            else:
                raise asyncio.CancelledError()
        await orig_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)

    task = asyncio.create_task(bootstrap_loop(client, seeded_factory, settings, ready))
    with pytest.raises(asyncio.CancelledError):
        await task

    assert sleep_delays[:2] == [1.0, 2.0]
    assert ready.is_set()
    st = get_bootstrap_status(settings)
    assert st["completed"] is True
    assert st["last_error"] == "reconcile transient failure"
    assert st["triage_consumer_gated"] is False

    # Verify a fresh newer snapshot still applies cleanly
    resp2 = S3FleetStateResponse(
        snapshot_at=t0 + timedelta(seconds=30),
        bases=[
            S3FleetStateSnapshot(
                base_id="base-delhi-01",
                reserved_by_subtype={"drone:quadcopter": 5},
            )
        ],
    )
    assert await bootstrap_once(FakeS3Client(resp2), seeded_factory) == (1, 0)
