"""Async HTTP client fetching static config and live fleet state from S3."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx
import structlog
from pydantic import ValidationError

from app.schemas import S3BasesConfig, S3FleetState

logger = structlog.get_logger(__name__)


class FetchFailed(Exception):
    """Raised when an upstream S3 HTTP call fails after retries."""


class S3Client:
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

    async def _fetch_json(self, path: str, event_name: str) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        last_error = ""
        for attempt in range(1, self.retries + 1):
            t0 = time.perf_counter()
            status_code: int | str = "error"
            try:
                resp = await self._http.get(url, timeout=self.timeout_seconds)
                status_code = resp.status_code
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                logger.info(event_name, attempt=attempt, status=status_code, latency_ms=latency_ms)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code >= 500:
                    last_error = f"HTTP {resp.status_code}"
                else:
                    raise FetchFailed(f"Unexpected S3 status HTTP {resp.status_code}")
            except FetchFailed:
                raise
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    event_name,
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                    error=last_error,
                )
            if attempt < self.retries:
                delay = self.backoff_seconds[min(attempt - 1, len(self.backoff_seconds) - 1)]
                await self._sleep(delay)
        raise FetchFailed(f"Failed fetching {path} from S3: {last_error}")

    async def fetch_config(self) -> S3BasesConfig:
        raw = await self._fetch_json("/api/v1/admin/config", "s10.fetch.s3.config")
        try:
            return S3BasesConfig.model_validate(raw)
        except ValidationError as exc:
            raise FetchFailed(f"Invalid S3 config response: {exc}") from exc

    async def fetch_fleet_state(self) -> S3FleetState:
        raw = await self._fetch_json("/api/v1/fleet-state", "s10.fetch.s3.fleet_state")
        try:
            return S3FleetState.model_validate(raw)
        except ValidationError as exc:
            raise FetchFailed(f"Invalid S3 fleet-state response: {exc}") from exc

    async def probe_health(self, timeout_seconds: float = 2.0) -> bool:
        try:
            resp = await self._http.get(f"{self.base_url}/health", timeout=timeout_seconds)
            return resp.status_code == 200
        except Exception:
            return False
