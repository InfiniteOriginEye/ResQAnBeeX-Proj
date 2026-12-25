"""Tests for S3Client retries, error handling, health probe, and structured logs."""

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

import app.clients.s3_client as s3_client_mod
from app.clients.s3_client import FetchFailed, S3Client


class _CaptureLogger:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def info(self, event: str, **kwargs: Any) -> None:
        self.events.append(("info", event, kwargs))

    def warning(self, event: str, **kwargs: Any) -> None:
        self.events.append(("warning", event, kwargs))


async def _no_sleep(_seconds: float) -> None:
    return None


async def test_fetch_config_and_fleet_state_200(monkeypatch: pytest.MonkeyPatch) -> None:
    cap = _CaptureLogger()
    monkeypatch.setattr(s3_client_mod, "logger", cap)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/admin/config":
            return httpx.Response(
                200,
                json={
                    "source": "bases.yaml",
                    "bases": [
                        {
                            "base_id": "base-delhi-01",
                            "base_name": "Delhi",
                            "fleet": {"drone": {"quadcopter": 10}},
                        }
                    ],
                },
            )
        if request.url.path == "/api/v1/fleet-state":
            return httpx.Response(
                200,
                json={
                    "snapshot_at": datetime.now(UTC).isoformat(),
                    "bases": [
                        {
                            "base_id": "base-delhi-01",
                            "reserved_by_subtype": {"drone:quadcopter": 3},
                        }
                    ],
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client("http://s3-mock:8003", http, sleep_fn=_no_sleep)
        cfg = await client.fetch_config()
        fleet = await client.fetch_fleet_state()

    assert cfg.bases[0].base_id == "base-delhi-01"
    assert cfg.bases[0].fleet["drone"]["quadcopter"] == 10
    assert fleet.bases[0].reserved_by_subtype["drone:quadcopter"] == 3
    names = [e[1] for e in cap.events]
    assert "s10.fetch.s3.config" in names
    assert "s10.fetch.s3.fleet_state" in names


async def test_fetch_retries_on_5xx_then_succeeds() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"bases": [], "source": "bases.yaml"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            "http://s3-mock:8003",
            http,
            retries=3,
            backoff_seconds=[0.0, 0.0],
            sleep_fn=_no_sleep,
        )
        cfg = await client.fetch_config()

    assert attempts == 3
    assert cfg.bases == []


async def test_fetch_raises_on_4xx_without_retry() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client("http://s3-mock:8003", http, retries=3, sleep_fn=_no_sleep)
        with pytest.raises(FetchFailed, match="404"):
            await client.fetch_config()

    assert attempts == 1


async def test_fetch_raises_after_timeout_retries() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            "http://s3-mock:8003",
            http,
            retries=2,
            backoff_seconds=[0.0],
            sleep_fn=_no_sleep,
        )
        with pytest.raises(FetchFailed, match="ReadTimeout"):
            await client.fetch_fleet_state()

    assert attempts == 2


async def test_probe_health() -> None:
    def ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok"})

    def fail_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http:
        assert await S3Client("http://s3-mock:8003", http).probe_health() is True
    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as http:
        assert await S3Client("http://s3-mock:8003", http).probe_health() is False
