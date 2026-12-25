"""Async NATS JetStream consumer for `dispatch.ready` with DLQ routing."""

import asyncio
import json
from typing import Any

import nats
import structlog
from nats.aio.client import Client as NATSClient
from nats.js import JetStreamContext

from app.consumers.base import DispatchHandler, handle_raw_dispatch_message
from app.metrics import CONSUMER_RUNNING_GAUGE

logger = structlog.get_logger(__name__)


class NATSDispatchConsumer:
    name: str = "nats"

    def __init__(
        self,
        url: str,
        subject: str = "dispatch.ready",
        durable: str = "s3-swarm-command",
        dlq_subject: str = "dispatch.dlq",
        reservation_retries: int = 3,
    ) -> None:
        self.url = url
        self.subject = subject
        self.durable = durable
        self.dlq_subject = dlq_subject
        self.reservation_retries = reservation_retries
        self._nc: NATSClient | None = None
        self._js: JetStreamContext | None = None
        self._sub: Any = None
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        self._nc = await nats.connect(servers=[self.url])
        self._js = self._nc.jetstream()
        self._stop_event.clear()
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)

    async def stop(self) -> None:
        self._stop_event.set()
        self.is_running = False
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
        if self._sub is not None:
            try:
                await self._sub.unsubscribe()
            except Exception:
                pass
            self._sub = None
        if self._nc is not None:
            try:
                await self._nc.drain()
            finally:
                await self._nc.close()
            self._nc = None
            self._js = None

    async def _publish_dlq(self, payload: dict[str, Any]) -> None:
        if self._nc is not None and self._nc.is_connected:
            raw = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
            if self._js is not None:
                await self._js.publish(self.dlq_subject, raw)
            else:
                await self._nc.publish(self.dlq_subject, raw)

    async def run(self, on_dispatch: DispatchHandler) -> None:
        if self._js is None:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
            return
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)
        try:
            self._sub = await self._js.pull_subscribe(self.subject, durable=self.durable)
            while not self._stop_event.is_set():
                try:
                    msgs = await self._sub.fetch(batch=10, timeout=1.0)
                except TimeoutError:
                    continue
                except Exception as exc:
                    if "timeout" in str(exc).lower():
                        continue
                    logger.error("s3.consume.poll_error", bus=self.name, error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for msg in msgs:
                    try:
                        ok = await handle_raw_dispatch_message(
                            raw_bytes=msg.data,
                            bus=self.name,
                            on_dispatch=on_dispatch,
                            dlq_publish=self._publish_dlq,
                            reservation_retries=self.reservation_retries,
                        )
                        if ok:
                            await msg.ack()
                        else:
                            await msg.nak()
                    except Exception as exc:
                        logger.error("s3.consume.error", bus=self.name, error=str(exc))
                        await msg.nak()
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
