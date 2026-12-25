"""Async Kafka consumer for `dispatch.ready` with manual commit and DLQ routing."""

import asyncio
import json
from typing import Any

import structlog
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from app.consumers.base import DispatchHandler, handle_raw_dispatch_message
from app.metrics import CONSUMER_RUNNING_GAUGE

logger = structlog.get_logger(__name__)


class KafkaDispatchConsumer:
    name: str = "kafka"

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str = "dispatch.ready",
        group_id: str = "s3-swarm-command",
        dlq_topic: str = "dispatch.dlq",
        reservation_retries: int = 3,
        consumer_client: Any | None = None,
        dlq_producer: Any | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic = topic
        self.group_id = group_id
        self.dlq_topic = dlq_topic
        self.reservation_retries = reservation_retries
        self._consumer = consumer_client
        self._dlq_producer = dlq_producer
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        if self._consumer is None:
            self._consumer = AIOKafkaConsumer(
                self.topic,
                bootstrap_servers=self.bootstrap_servers,
                group_id=self.group_id,
                auto_offset_reset="earliest",
                enable_auto_commit=False,
            )
            await self._consumer.start()
        if self._dlq_producer is None:
            self._dlq_producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                acks="all",
                value_serializer=lambda v: json.dumps(v, separators=(",", ":"), default=str).encode(
                    "utf-8"
                ),
            )
            await self._dlq_producer.start()
        self._stop_event.clear()
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)

    async def stop(self) -> None:
        self._stop_event.set()
        self.is_running = False
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
        if self._consumer is not None:
            try:
                await self._consumer.stop()
            finally:
                self._consumer = None
        if self._dlq_producer is not None:
            try:
                await self._dlq_producer.stop()
            finally:
                self._dlq_producer = None

    async def _publish_dlq(self, payload: dict[str, Any]) -> None:
        if self._dlq_producer is not None:
            await self._dlq_producer.send_and_wait(self.dlq_topic, value=payload)

    async def process_record(self, record: Any, on_dispatch: DispatchHandler) -> bool:
        try:
            should_commit = await handle_raw_dispatch_message(
                raw_bytes=record.value,
                bus=self.name,
                on_dispatch=on_dispatch,
                dlq_publish=self._publish_dlq,
                reservation_retries=self.reservation_retries,
            )
        except Exception as exc:
            logger.error("s3.consume.error", bus=self.name, error=str(exc))
            return False

        if should_commit and self._consumer is not None:
            await self._consumer.commit()
            return True
        return False

    async def run(self, on_dispatch: DispatchHandler) -> None:
        if self._consumer is None:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
            return
        self.is_running = True
        CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(1)
        try:
            while not self._stop_event.is_set():
                try:
                    batch = await self._consumer.getmany(timeout_ms=1000, max_records=25)
                except Exception as exc:
                    logger.error("s3.consume.poll_error", bus=self.name, error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for _tp, records in batch.items():
                    for record in records:
                        ok = await self.process_record(record, on_dispatch)
                        if not ok:
                            await asyncio.sleep(1.0)
                            break
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
