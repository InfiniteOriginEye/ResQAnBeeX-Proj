"""Tests for S3Client.fetch_config() retries, error handling, and response parsing."""

import httpx
import pytest

from app.clients.s1_client import FetchFailed
from app.clients.s3_client import S3Client


async def _no_sleep(_sec: float) -> None:
    return None


async def test_fetch_config_success_and_retry_on_5xx():
    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="temp down")
        return httpx.Response(
            200,
            json={
                "source": "bases.yaml",
                "bases": [
                    {
                        "base_id": "base-delhi-01",
                        "base_name": "Delhi",
                        "latitude": 28.6,
                        "longitude": 77.2,
                        "fleet": {"drone": {"quadcopter": 10}},
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        client = S3Client("http://s3", hc, retries=3, backoff_seconds=[0.0], sleep_fn=_no_sleep)
        cfg = await client.fetch_config()
    assert calls == 2
    assert cfg.bases[0].fleet["drone"]["quadcopter"] == 10


async def test_fetch_config_timeout_and_4xx_raise():
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    def not_found_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="nope")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as c1:
        with pytest.raises(FetchFailed, match="ReadTimeout"):
            await S3Client("http://s3", c1, retries=2, sleep_fn=_no_sleep).fetch_config()

    async with httpx.AsyncClient(transport=httpx.MockTransport(not_found_handler)) as c2:
        with pytest.raises(FetchFailed, match="HTTP 404"):
            await S3Client("http://s3", c2, retries=3, sleep_fn=_no_sleep).fetch_config()
