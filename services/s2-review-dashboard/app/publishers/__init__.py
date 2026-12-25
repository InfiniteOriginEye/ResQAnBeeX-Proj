"""Bus-agnostic publisher protocol and composite publisher for `incidents.approved`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

import structlog

from app.metrics import OUTBOX_PUBLISH_FAILURES_TOTAL

logger = structlog.get_logger(__name__)


class Publisher(Protocol):
    name: str
    topic: str

    def is_healthy(self) -> bool: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None: ...


class NullPublisher:
    name: str = "null"

    def __init__(self, topic: str = "incidents.approved") -> None:
        self.topic = topic

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None:
        return None


class KafkaPublisher:
    name: str = "kafka"

    def __init__(self, bootstrap_servers: str, topic: str = "incidents.approved") -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self._producer: Any = None
        self._healthy = False

    def is_healthy(self) -> bool:
        return self._healthy

    async def start(self) -> None:
        import json

        from aiokafka import AIOKafkaProducer

        self._producer = AIOKafkaProducer(
            bootstrap_servers=self.bootstrap_servers,
            acks="all",
            value_serializer=lambda v: json.dumps(v, separators=(",", ":"), default=str).encode(
                "utf-8"
            ),
            key_serializer=lambda k: k.encode("utf-8") if isinstance(k, str) else k,
        )
        await self._producer.start()
        self._healthy = True

    async def stop(self) -> None:
        self._healthy = False
        if self._producer is not None:
            try:
                await self._producer.stop()
            finally:
                self._producer = None

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None:
        if self._producer is None:
            raise RuntimeError("Kafka producer not started")
        key = partition_key or str(event.get("incident_id", ""))
        await self._producer.send_and_wait(topic_override or self.topic, value=event, key=key)


class NATSPublisher:
    name: str = "nats"

    def __init__(self, url: str, subject: str = "incidents.approved") -> None:
        self.url = url
        self.topic = subject
        self._nc: Any = None
        self._js: Any = None
        self._healthy = False

    def is_healthy(self) -> bool:
        return self._healthy

    async def start(self) -> None:
        import nats

        self._nc = await nats.connect(servers=[self.url])
        self._js = self._nc.jetstream()
        self._healthy = True

    async def stop(self) -> None:
        self._healthy = False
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
        import json

        if self._js is None:
            raise RuntimeError("NATS JetStream not connected")
        raw = json.dumps(event, separators=(",", ":"), default=str).encode("utf-8")
        await self._js.publish(topic_override or self.topic, raw)


class CompositePublisher:
    def __init__(self, publishers: Sequence[Publisher]) -> None:
        self.publishers: list[Publisher] = list(publishers)

    def statuses(self) -> dict[str, str]:
        by_name = {p.name: p for p in self.publishers}
        return {
            bus: (
                "ok"
                if (bus in by_name and by_name[bus].is_healthy())
                else ("down" if bus in by_name else "disabled")
            )
            for bus in ("kafka", "nats")
        }

    async def stop(self) -> None:
        for pub in self.publishers:
            try:
                await pub.stop()
            except Exception as exc:
                logger.warning("s2.publisher.stop_error", bus=pub.name, error=str(exc))

    async def publish(
        self,
        event: dict[str, Any],
        *,
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None:
        for pub in self.publishers:
            try:
                await pub.publish(event, topic_override=topic_override, partition_key=partition_key)
            except Exception:
                OUTBOX_PUBLISH_FAILURES_TOTAL.labels(bus=pub.name).inc()
                raise
