"""Tests for S3Client retries, 500 handling, malformed body, timeout, and logging."""

import httpx
import pytest
from pydantic import ValidationError

import app.clients.s3_client as s3_client_mod
from app.clients.s1_client import FetchFailed
from app.clients.s3_client import S3Client

VALID_PAYLOAD = {
    "snapshot_at": "2026-12-25T10:30:00Z",
    "bases": [
        {
            "base_id": "base-delhi-01",
            "reserved_by_subtype": {"drone:quadcopter": 3, "personnel:medic": 2},
        }
    ],
}


async def _no_sleep(_delay: float) -> None:
    return None


async def test_s3_client_200_succeeds_and_uses_configured_url(monkeypatch):
    seen_urls: list[str] = []
    recorded: list[dict] = []

    class _CaptureLogger:
        def info(self, event: str, **kwargs) -> None:
            recorded.append({"event": event, **kwargs})

        def warning(self, event: str, **kwargs) -> None:
            recorded.append({"event": event, **kwargs})

    monkeypatch.setattr(s3_client_mod, "logger", _CaptureLogger())

    def handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        return httpx.Response(200, json=VALID_PAYLOAD)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            base_url="http://custom-s3:9999/",
            http_client=http,
            sleep_fn=_no_sleep,
        )
        res = await client.fetch_fleet_state()

    assert seen_urls == ["http://custom-s3:9999/api/v1/fleet-state"]
    assert len(res.bases) == 1
    assert res.bases[0].reserved_by_subtype["drone:quadcopter"] == 3
    assert any(
        entry.get("event") == "s6.fetch.s3.fleet_state" and entry.get("attempt") == 1
        for entry in recorded
    )


async def test_s3_client_500_exhausted_raises_fetch_failed():
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(500, text="boom")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            base_url="http://s3:8003",
            http_client=http,
            retries=3,
            sleep_fn=_no_sleep,
        )
        with pytest.raises(FetchFailed):
            await client.fetch_fleet_state()
    assert attempts == 3


async def test_s3_client_500_then_200_recovers():
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(500, text="transient")
        return httpx.Response(200, json=VALID_PAYLOAD)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            base_url="http://s3:8003",
            http_client=http,
            retries=3,
            sleep_fn=_no_sleep,
        )
        res = await client.fetch_fleet_state()
    assert attempts == 2
    assert res.bases[0].base_id == "base-delhi-01"


async def test_s3_client_malformed_body_raises_validation_error():
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "shape"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(base_url="http://s3:8003", http_client=http, sleep_fn=_no_sleep)
        with pytest.raises(ValidationError):
            await client.fetch_fleet_state()


async def test_s3_client_timeout_raises_fetch_failed():
    def handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = S3Client(
            base_url="http://s3:8003",
            http_client=http,
            retries=2,
            sleep_fn=_no_sleep,
        )
        with pytest.raises(FetchFailed):
            await client.fetch_fleet_state()
