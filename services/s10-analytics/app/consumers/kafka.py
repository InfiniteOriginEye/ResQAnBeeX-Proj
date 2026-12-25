"""Multi-topic aiokafka consumer subscribing to all 9 pipeline topics."""

import asyncio
from typing import Any

import structlog
from aiokafka import AIOKafkaConsumer

from app.consumers.base import DlqSink, EventHandler, handle_raw_pipeline_event
from app.metrics import CONSUMER_RUNNING_GAUGE

logger = structlog.get_logger(__name__)


class KafkaAnalyticsConsumer:
    name: str = "kafka"

    def __init__(
        self,
        bootstrap_servers: str,
        topics: list[str],
        group_id: str = "s10-analytics",
        dlq_sink: DlqSink | None = None,
        consumer_client: Any | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topics = list(topics)
        self.group_id = group_id
        self._dlq_sink = dlq_sink
        self._consumer = consumer_client
        self.is_running = False
        self._stop_event = asyncio.Event()

    def status(self) -> str:
        return "running" if self.is_running else "stopped"

    async def start(self) -> None:
        if self._consumer is None:
            self._consumer = AIOKafkaConsumer(
                *self.topics,
                bootstrap_servers=self.bootstrap_servers,
                group_id=self.group_id,
                auto_offset_reset="earliest",
                enable_auto_commit=False,
            )
            await self._consumer.start()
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

    async def process_record(self, record: Any, on_event: EventHandler) -> bool:
        try:
            should_commit = await handle_raw_pipeline_event(
                raw_bytes=record.value,
                event_type=str(record.topic),
                bus="kafka",
                on_event=on_event,
                dlq_sink=self._dlq_sink,
            )
        except Exception as exc:
            logger.error("s10.consume.error", bus="kafka", topic=record.topic, error=str(exc))
            return False

        if should_commit and self._consumer is not None:
            await self._consumer.commit()
            return True
        return False

    async def run(self, on_event: EventHandler) -> None:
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
                    logger.error("s10.consume.poll_error", bus="kafka", error=str(exc))
                    await asyncio.sleep(1.0)
                    continue
                for _tp, records in batch.items():
                    for record in records:
                        ok = await self.process_record(record, on_event)
                        if not ok:
                            await asyncio.sleep(1.0)
                            break
        finally:
            self.is_running = False
            CONSUMER_RUNNING_GAUGE.labels(bus=self.name).set(0)
