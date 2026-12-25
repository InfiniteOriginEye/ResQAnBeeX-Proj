"""NATS JetStream publisher for `mission.assigned` / `mission.rejected`."""

import json
from typing import Any

import nats
from nats.aio.client import Client as NATSClient
from nats.js import JetStreamContext


class NATSPublisher:
    name: str = "nats"

    def __init__(self, url: str, subject: str = "mission.assigned") -> None:
        self.url = url
        self.topic = subject
        self._nc: NATSClient | None = None
        self._js: JetStreamContext | None = None

    def is_healthy(self) -> bool:
        return self._nc is not None and self._nc.is_connected

    async def start(self) -> None:
        if self._nc is not None and self._nc.is_connected:
            return
        self._nc = await nats.connect(servers=[self.url])
        self._js = self._nc.jetstream()

    async def stop(self) -> None:
        if self._nc is not None:
            try:
                await self._nc.drain()
            finally:
                await self._nc.close()
            self._nc = None
            self._js = None

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None:
        if self._nc is None or not self._nc.is_connected:
            raise RuntimeError("NATS publisher is not connected")
        payload = json.dumps(event, separators=(",", ":"), default=str).encode("utf-8")
        target = topic_override or self.topic
        if self._js is not None:
            await self._js.publish(target, payload)
        else:
            await self._nc.publish(target, payload)
