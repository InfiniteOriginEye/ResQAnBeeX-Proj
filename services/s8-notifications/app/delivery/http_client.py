"""Async HTTP POST client for webhook delivery with typed errors."""

import httpx


class DeliveryTimeout(Exception):
    """Raised when the webhook target exceeds the configured request timeout."""


class DeliveryNetworkError(Exception):
    """Raised on connection/TLS/network failure before receiving an HTTP response."""


async def post_webhook(
    client: httpx.AsyncClient,
    *,
    url: str,
    raw_body: bytes,
    signature: str,
    delivery_id: str,
    timeout_seconds: float = 10.0,
) -> tuple[int, str]:
    """Send exact raw_body bytes with X-ResQ-Signature and X-ResQ-Delivery-ID headers.

    Non-2xx responses are returned as (status_code, truncated_body) rather than raised.
    """
    headers = {
        "Content-Type": "application/json",
        "X-ResQ-Signature": signature,
        "X-ResQ-Delivery-ID": delivery_id,
        "User-Agent": "ResQAnBeeX-S8/1.0",
    }
    try:
        resp = await client.post(url, content=raw_body, headers=headers, timeout=timeout_seconds)
    except httpx.TimeoutException as exc:
        raise DeliveryTimeout(f"timeout after {timeout_seconds}s: {exc}") from exc
    except httpx.RequestError as exc:
        raise DeliveryNetworkError(f"network error: {exc}") from exc
    return resp.status_code, resp.text[:1000]
