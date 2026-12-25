"""Composite consumer fan-in for Kafka + NATS mission.* consumers."""

import asyncio
from collections.abc import Sequence
from typing import Any

import structlog

from app.consumers.base import EventHandler

logger = structlog.get_logger(__name__)


class CompositeConsumer:
    def __init__(self, consumers: Sequence[Any]) -> None:
        self.consumers: list[Any] = list(consumers)

    def statuses(self) -> dict[str, str]:
        by_name = {c.name: c for c in self.consumers}
        return {
            key: (by_name[key].status() if key in by_name else "disabled")
            for key in ("kafka", "nats")
        }

    async def start(self) -> None:
        for consumer in self.consumers:
            try:
                await consumer.start()
            except Exception as exc:
                logger.error("s8.consumer.start_failed", bus=consumer.name, error=str(exc))

    async def stop(self) -> None:
        for consumer in self.consumers:
            await consumer.stop()

    async def run(self, on_event: EventHandler) -> None:
        if not self.consumers:
            return
        await asyncio.gather(*(c.run(on_event) for c in self.consumers))
