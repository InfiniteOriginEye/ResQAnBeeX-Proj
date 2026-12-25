"""Multi-subject NATS JetStream consumer subscribing to all S3 mission.* subjects."""

import asyncio
import json
from typing import Any

import nats
import structlog
from nats.aio.client import Client as NATSClient
from nats.js import JetStreamContext

from app.consumers.base import EventHandler, handle_raw_mission_event
from app.metrics import CONSUMER_RUNNING_GAUGE

logger = structlog.get_logger(__name__)


class NATSMissionConsumer:
    name: str = "nats"

    def __init__(
        self,
        url: str,
        subjects: list[str],
        durable: str = "s8-notifications",
        dlq_subject: str = "notifications.dlq",
    ) -> None:
        self.url = url
        self.subjects = list(subjects)
        self.durable = durable
        self.dlq_subject = dlq_subject
        self._nc: NATSClient | None = None
        self._js: JetStreamContext | None = None
        self._subs: list[Any] = []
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
        for sub in self._subs:
            try:
                await sub.unsubscribe()
            except Exception:
                pass
        self._subs.clear()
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

    async def _poll_subject(self, subject: str, on_event: EventHandler) -> None:
        assert self._js is not None
        durable_name = f"{self.durable}-{subject.replace('.', '-')}"
        sub = await self._js.pull_subscribe(subject, durable=durable_name)
        self._subs.append(sub)
        while not self._stop_event.is_set():
            try:
                msgs = await sub.fetch(batch=10, timeout=1.0)
            except TimeoutError:
                continue
            except Exception as exc:
                if "timeout" in str(exc).lower():
                    continue
                logger.error("s8.consume.poll_error", bus="nats", subject=subject, error=str(exc))
                await asyncio.sleep(1.0)
                continue
            for msg in msgs:
                try:
                    ok = await handle_raw_mission_event(
                        raw_bytes=msg.data,
                        event_type=str(getattr(msg, "subject", subject)),
                        bus="nats",
                        on_event=on_event,
                        dlq_publish=self._publish_dlq,
                    )
                    if ok:
                        await msg.ack()
                    else:
                        await msg.nak()
                except Exception as exc:
                    logger.error("s8.consume.error", bus="nats", subject=subject, error=str(exc))
                    await msg.nak()

    async def run(self, on_event: EventHandler) -> None:
        if self._js is None:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
            return
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)
        try:
            await asyncio.gather(*(self._poll_subject(s, on_event) for s in self.subjects))
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
