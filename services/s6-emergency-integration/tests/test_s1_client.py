"""Tests for S1Client retries, 404, 500 exhaustion, retry recovery, and timeouts."""

import uuid

import httpx
import pytest

from app.clients.s1_client import FetchFailed, IncidentNotFound, S1Client


async def _noop_sleep(_s: float) -> None:
    return None


def _sample_s1_json(inc_id: str) -> dict:
    return {
        "id": inc_id,
        "incident_type": "flood",
        "severity": "high",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "extra_field": "ignored",
    }


async def test_s1_client_200_succeeds():
    inc_id = str(uuid.uuid4())
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json=_sample_s1_json(inc_id)))
    async with httpx.AsyncClient(transport=transport) as http:
        client = S1Client("http://s1:8001", http, sleep_fn=_noop_sleep)
        inc = await client.fetch_incident(inc_id)
    assert str(inc.id) == inc_id
    assert inc.latitude == 28.6139


async def test_s1_client_404_raises_not_found():
    transport = httpx.MockTransport(lambda _req: httpx.Response(404, json={"detail": "not found"}))
    async with httpx.AsyncClient(transport=transport) as http:
        client = S1Client("http://s1:8001", http, sleep_fn=_noop_sleep)
        with pytest.raises(IncidentNotFound):
            await client.fetch_incident(uuid.uuid4())


async def test_s1_client_500_exhausts_retries_and_raises_fetch_failed():
    calls = 0

    def _handler(_req):
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"detail": "boom"})

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = S1Client("http://s1:8001", http, retries=3, sleep_fn=_noop_sleep)
        with pytest.raises(FetchFailed):
            await client.fetch_incident(uuid.uuid4())
    assert calls == 3


async def test_s1_client_500_then_200_recovers():
    inc_id = str(uuid.uuid4())
    calls = 0

    def _handler(_req):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(500)
        return httpx.Response(200, json=_sample_s1_json(inc_id))

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = S1Client("http://s1:8001", http, retries=3, sleep_fn=_noop_sleep)
        inc = await client.fetch_incident(inc_id)
    assert calls == 2
    assert str(inc.id) == inc_id


async def test_s1_client_timeout_raises_fetch_failed():
    def _handler(req):
        raise httpx.ReadTimeout("timed out", request=req)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = S1Client("http://s1:8001", http, retries=2, sleep_fn=_noop_sleep)
        with pytest.raises(FetchFailed):
            await client.fetch_incident(uuid.uuid4())
