"""Tests for async webhook HTTP client headers, exact raw body, timeouts, and network errors."""

import httpx
import pytest

from app.delivery.http_client import DeliveryNetworkError, DeliveryTimeout, post_webhook


async def test_http_client_headers_exact_body_and_non_2xx():
    captured = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(req.headers)
        captured["body"] = req.content
        return httpx.Response(500, text="server err" * 200)

    raw = b'{"a":1,"b":2}'
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        code, body = await post_webhook(
            client,
            url="http://target/webhook",
            raw_body=raw,
            signature="deadbeef",
            delivery_id="del-123",
        )
    assert code == 500
    assert len(body) == 1000
    assert captured["body"] == raw
    assert captured["headers"]["x-resq-signature"] == "deadbeef"
    assert captured["headers"]["x-resq-delivery-id"] == "del-123"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["user-agent"] == "ResQAnBeeX-S8/1.0"


async def test_http_client_timeout_and_network_error():
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    def net_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as c1:
        with pytest.raises(DeliveryTimeout):
            await post_webhook(c1, url="http://x", raw_body=b"{}", signature="s", delivery_id="1")

    async with httpx.AsyncClient(transport=httpx.MockTransport(net_handler)) as c2:
        with pytest.raises(DeliveryNetworkError):
            await post_webhook(c2, url="http://x", raw_body=b"{}", signature="s", delivery_id="1")
