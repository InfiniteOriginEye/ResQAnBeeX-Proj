"""No-op, Kafka, NATS, and Composite publishers for flat S4/S5 events."""

import json
from collections.abc import Sequence
from typing import Any

import nats
import structlog
from aiokafka import AIOKafkaProducer

logger = structlog.get_logger(__name__)


class NullPublisher:
    name: str = "null"

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        return None


class KafkaEventPublisher:
    name: str = "kafka"

    def __init__(self, bootstrap_servers: str, producer: Any | None = None) -> None:
        self.bootstrap_servers = bootstrap_servers
        self._producer = producer

    async def start(self) -> None:
        if self._producer is None:
            self._producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                acks="all",
                value_serializer=lambda v: json.dumps(v, separators=(",", ":"), default=str).encode(
                    "utf-8"
                ),
            )
            await self._producer.start()

    async def stop(self) -> None:
        if self._producer is not None:
            try:
                await self._producer.stop()
            finally:
                self._producer = None

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        if self._producer is None:
            raise RuntimeError("KafkaEventPublisher not started")
        key = str(event.get("mission_id") or event.get("drone_id") or "").encode("utf-8") or None
        await self._producer.send_and_wait(topic, value=event, key=key)


class NATSEventPublisher:
    name: str = "nats"

    def __init__(self, url: str) -> None:
        self.url = url
        self._nc: Any | None = None
        self._js: Any | None = None

    async def start(self) -> None:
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

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        if self._nc is None or not self._nc.is_connected:
            raise RuntimeError("NATSEventPublisher not connected")
        raw = json.dumps(event, separators=(",", ":"), default=str).encode("utf-8")
        if self._js is not None:
            await self._js.publish(topic, raw)
        else:
            await self._nc.publish(topic, raw)


class CompositeEventPublisher:
    """Publishes sequentially to all enabled buses; returns True only if all succeed."""

    def __init__(self, publishers: Sequence[Any]) -> None:
        self.publishers: list[Any] = list(publishers)

    async def start(self) -> None:
        for pub in self.publishers:
            try:
                await pub.start()
            except Exception as exc:
                logger.error("s45.publisher.start_failed", bus=pub.name, error=str(exc))

    async def stop(self) -> None:
        for pub in self.publishers:
            try:
                await pub.stop()
            except Exception:
                pass

    async def publish(self, topic: str, event: dict[str, Any]) -> bool:
        if not self.publishers:
            return False
        all_ok = True
        for pub in self.publishers:
            try:
                await pub.publish(topic, event)
            except Exception as exc:
                all_ok = False
                logger.error(
                    "s45.publisher.failed",
                    bus=getattr(pub, "name", "unknown"),
                    topic=topic,
                    error=str(exc),
                )
        return all_ok
