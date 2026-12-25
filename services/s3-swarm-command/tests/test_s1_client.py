"""Tests for S3 S1Client retries, 404, 500 exhaustion, retry recovery, and timeouts."""

import uuid

import httpx
import pytest

from app.clients.s1_client import FetchFailed, IncidentNotFound, S1Client


async def _noop_sleep(_s: float) -> None:
    return None


def _s1_payload(inc_id: str) -> dict:
    return {
        "id": inc_id,
        "latitude": 28.6139,
        "longitude": 77.2090,
        "incident_type": "flood",
        "severity": "high",
        "title": "Test",
    }


async def test_s1_client_200_404_500_recovery_and_timeout():
    inc_id = str(uuid.uuid4())
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=_s1_payload(inc_id)))
    ) as http:
        res = await S1Client("http://s1:8001", http, sleep_fn=_noop_sleep).fetch_incident(inc_id)
        assert str(res.id) == inc_id

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(404))
    ) as http:
        with pytest.raises(IncidentNotFound):
            await S1Client("http://s1:8001", http, sleep_fn=_noop_sleep).fetch_incident(inc_id)

    calls = 0

    def _always_500(_r):
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_always_500)) as http:
        with pytest.raises(FetchFailed):
            await S1Client("http://s1:8001", http, retries=3, sleep_fn=_noop_sleep).fetch_incident(
                inc_id
            )
    assert calls == 3

    calls2 = 0

    def _flaky(_r):
        nonlocal calls2
        calls2 += 1
        return httpx.Response(500) if calls2 == 1 else httpx.Response(200, json=_s1_payload(inc_id))

    async with httpx.AsyncClient(transport=httpx.MockTransport(_flaky)) as http:
        res2 = await S1Client(
            "http://s1:8001", http, retries=3, sleep_fn=_noop_sleep
        ).fetch_incident(inc_id)
        assert str(res2.id) == inc_id and calls2 == 2

    def _timeout(req):
        raise httpx.ReadTimeout("timeout", request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout)) as http:
        with pytest.raises(FetchFailed):
            await S1Client("http://s1:8001", http, retries=2, sleep_fn=_noop_sleep).fetch_incident(
                inc_id
            )
