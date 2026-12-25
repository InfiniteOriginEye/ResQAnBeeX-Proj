"""Async HTTP client fetching flat IncidentOut from S1 with retries and backoff."""

import asyncio
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import structlog

from app.metrics import S1_FETCH_ATTEMPTS_TOTAL, S1_FETCH_LATENCY_SECONDS
from app.schemas import IncidentIn

logger = structlog.get_logger(__name__)


class IncidentNotFound(Exception):
    """Raised when S1 returns 404 for the requested incident_id."""


class FetchFailed(Exception):
    """Raised when fetching from S1 fails after exhausting retries."""


class S1Client:
    """Fetches incident coordinates and metadata from S1 using a shared AsyncClient."""

    def __init__(
        self,
        base_url: str,
        http_client: httpx.AsyncClient,
        *,
        timeout_seconds: float = 5.0,
        retries: int = 3,
        backoff_seconds: list[float] | None = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = http_client
        self.timeout_seconds = timeout_seconds
        self.retries = max(1, retries)
        self.backoff_seconds = backoff_seconds if backoff_seconds is not None else [1.0, 2.0, 4.0]
        self._sleep = sleep_fn

    async def probe_health(self) -> bool:
        try:
            resp = await self._http.get(
                f"{self.base_url}/health",
                timeout=min(2.0, self.timeout_seconds),
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def fetch_incident(self, incident_id: uuid.UUID | str) -> IncidentIn:
        url = f"{self.base_url}/api/v1/incidents/{incident_id}"
        last_error = ""

        for attempt in range(1, self.retries + 1):
            t0 = time.perf_counter()
            status_code: int | str = "error"
            try:
                resp = await self._http.get(url, timeout=self.timeout_seconds)
                status_code = resp.status_code
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                S1_FETCH_LATENCY_SECONDS.observe(latency_ms / 1000.0)
                logger.info(
                    "s6.fetch.s1",
                    incident_id=str(incident_id),
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                )

                if resp.status_code == 200:
                    S1_FETCH_ATTEMPTS_TOTAL.labels(result="ok").inc()
                    return IncidentIn.model_validate(resp.json())
                if resp.status_code == 404:
                    S1_FETCH_ATTEMPTS_TOTAL.labels(result="fail").inc()
                    raise IncidentNotFound(f"S1 incident {incident_id} not found")
                if resp.status_code >= 500:
                    S1_FETCH_ATTEMPTS_TOTAL.labels(result="fail").inc()
                    last_error = f"HTTP {resp.status_code}"
                else:
                    S1_FETCH_ATTEMPTS_TOTAL.labels(result="fail").inc()
                    raise FetchFailed(f"Unexpected S1 status HTTP {resp.status_code}")
            except (IncidentNotFound, FetchFailed):
                raise
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                S1_FETCH_LATENCY_SECONDS.observe(latency_ms / 1000.0)
                S1_FETCH_ATTEMPTS_TOTAL.labels(result="fail").inc()
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "s6.fetch.s1",
                    incident_id=str(incident_id),
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                    error=last_error,
                )

            if attempt < self.retries:
                delay = self.backoff_seconds[min(attempt - 1, len(self.backoff_seconds) - 1)]
                await self._sleep(delay)

        raise FetchFailed(f"Failed fetching S1 incident {incident_id}: {last_error}")
