"""Async Kafka publisher using aiokafka (acks='all') targeting `triage.completed`."""

import json
from typing import Any

from aiokafka import AIOKafkaProducer


class KafkaPublisher:
    name: str = "kafka"

    def __init__(self, bootstrap_servers: str, topic: str = "triage.completed") -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self._producer: AIOKafkaProducer | None = None

    def is_healthy(self) -> bool:
        return self._producer is not None

    async def start(self) -> None:
        if self._producer is not None:
            return
        producer = AIOKafkaProducer(
            bootstrap_servers=self.bootstrap_servers,
            acks="all",
            value_serializer=lambda v: json.dumps(v, separators=(",", ":"), default=str).encode(
                "utf-8"
            ),
            key_serializer=lambda k: k.encode("utf-8") if k is not None else None,
        )
        await producer.start()
        self._producer = producer

    async def stop(self) -> None:
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None

    async def publish(self, event: dict[str, Any], topic_override: str | None = None) -> None:
        if self._producer is None:
            raise RuntimeError("Kafka publisher is not started")
        # Partition key is incident_id (never triage result id or severity)
        raw_key = event.get("incident_id") or (event.get("data") or {}).get("incident_id") or ""
        key = str(raw_key) or None
        await self._producer.send_and_wait(topic_override or self.topic, value=event, key=key)
