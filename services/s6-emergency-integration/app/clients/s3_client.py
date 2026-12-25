"""Async HTTP client fetching full-fleet reservation snapshots from S3 with retries."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx
import structlog
from pydantic import ValidationError

from app.clients.s1_client import FetchFailed
from app.schemas import S3ConfigResponse, S3FleetStateResponse

logger = structlog.get_logger(__name__)


class S3Client:
    """Fetches authoritative fleet reservation state from S3 GET /api/v1/fleet-state."""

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

    async def fetch_fleet_state(self) -> S3FleetStateResponse:
        url = f"{self.base_url}/api/v1/fleet-state"
        last_error = ""

        for attempt in range(1, self.retries + 1):
            t0 = time.perf_counter()
            status_code: int | str = "error"
            try:
                resp = await self._http.get(url, timeout=self.timeout_seconds)
                status_code = resp.status_code
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                logger.info(
                    "s6.fetch.s3.fleet_state",
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                )

                if resp.status_code == 200:
                    return S3FleetStateResponse.model_validate(resp.json())
                if resp.status_code >= 500:
                    last_error = f"HTTP {resp.status_code}"
                else:
                    raise FetchFailed(f"Unexpected S3 status HTTP {resp.status_code}")
            except (FetchFailed, ValidationError):
                raise
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "s6.fetch.s3.fleet_state",
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                    error=last_error,
                )

            if attempt < self.retries:
                delay = self.backoff_seconds[min(attempt - 1, len(self.backoff_seconds) - 1)]
                await self._sleep(delay)

        raise FetchFailed(f"Failed fetching S3 fleet state: {last_error}")

    async def fetch_config(self) -> S3ConfigResponse:
        url = f"{self.base_url}/api/v1/admin/config"
        last_error = ""

        for attempt in range(1, self.retries + 1):
            t0 = time.perf_counter()
            status_code: int | str = "error"
            try:
                resp = await self._http.get(url, timeout=self.timeout_seconds)
                status_code = resp.status_code
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                logger.info(
                    "s6.fetch.s3.config",
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                )

                if resp.status_code == 200:
                    return S3ConfigResponse.model_validate(resp.json())
                if resp.status_code >= 500:
                    last_error = f"HTTP {resp.status_code}"
                else:
                    raise FetchFailed(f"Unexpected S3 config status HTTP {resp.status_code}")
            except (FetchFailed, ValidationError):
                raise
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "s6.fetch.s3.config",
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                    error=last_error,
                )

            if attempt < self.retries:
                delay = self.backoff_seconds[min(attempt - 1, len(self.backoff_seconds) - 1)]
                await self._sleep(delay)

        raise FetchFailed(f"Failed fetching S3 config: {last_error}")
