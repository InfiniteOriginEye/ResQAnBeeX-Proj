"""Tests for S4/S5 S3Client auto-complete retries, 404/409 handling, and logging."""

import uuid
from typing import Any

import httpx
import pytest

import app.clients.s3_client as s3_client_mod
from app.clients.s3_client import S3Client


class _CaptureLogger:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def info(self, event: str, **kwargs: Any) -> None:
        self.events.append(("info", event, kwargs))

    def warning(self, event: str, **kwargs: Any) -> None:
        self.events.append(("warning", event, kwargs))

    def error(self, event: str, **kwargs: Any) -> None:
        self.events.append(("error", event, kwargs))


async def _no_sleep(_seconds: float) -> None:
    return None


async def test_complete_mission_200_and_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    cap = _CaptureLogger()
    monkeypatch.setattr(s3_client_mod, "logger", cap)
    seen: dict[str, Any] = {}
    mission_id = uuid.uuid4()

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("X-API-Key")
        seen["body"] = req.content.decode("utf-8")
        return httpx.Response(200, json={"status": "completed"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client("http://s3-mock:8003", http, api_key="secret-key", sleep_fn=_no_sleep)
        ok = await client.complete_mission(mission_id, "drones_arrived")

    assert ok is True
    assert seen["url"] == f"http://s3-mock:8003/api/v1/missions/{mission_id}/complete"
    assert seen["key"] == "secret-key"
    assert "drones_arrived" in seen["body"]
    assert any(e[1] == "s45.fetch.s3.complete" for e in cap.events)


async def test_complete_mission_retries_on_500() -> None:
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(500) if attempts < 3 else httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            "http://s3-mock:8003",
            http,
            retries=3,
            backoff_seconds=[0.0, 0.0],
            sleep_fn=_no_sleep,
        )
        assert await client.complete_mission(uuid.uuid4(), "drones_arrived") is True
    assert attempts == 3


@pytest.mark.parametrize("code", [404, 409])
async def test_complete_mission_404_409_returns_false(code: int) -> None:
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(code)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client("http://s3-mock:8003", http, retries=3, sleep_fn=_no_sleep)
        assert await client.complete_mission(uuid.uuid4(), "drones_arrived") is False
    assert attempts == 1


async def test_complete_mission_timeout_returns_false_after_retries() -> None:
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            "http://s3-mock:8003",
            http,
            retries=2,
            backoff_seconds=[0.0],
            sleep_fn=_no_sleep,
        )
        assert await client.complete_mission(uuid.uuid4(), "drones_arrived") is False
    assert attempts == 2
