"""Composite consumer fanning in with bounded LRU deduplication by triage_result_id."""

import asyncio
from collections import OrderedDict
from collections.abc import Sequence
from typing import Any

import structlog

from app.consumers.base import Consumer, TriageHandler
from app.metrics import TRIAGE_DUPLICATE_TOTAL
from app.schemas import TriageIn

logger = structlog.get_logger(__name__)


class CompositeConsumer:
    """Runs multiple bus consumers concurrently, deduping by triage_result_id (LRU=1000)."""

    name: str = "composite"

    def __init__(self, consumers: Sequence[Consumer], lru_size: int = 1000) -> None:
        self.consumers: list[Consumer] = list(consumers)
        self._lru_size = lru_size
        self._seen: OrderedDict[str, None] = OrderedDict()

    @property
    def is_running(self) -> bool:
        return bool(self.consumers) and all(c.is_running for c in self.consumers)

    def statuses(self) -> dict[str, str]:
        by_name = {c.name: c for c in self.consumers}
        return {
            bus_name: (by_name[bus_name].status() if bus_name in by_name else "disabled")
            for bus_name in ("kafka", "nats")
        }

    def _is_seen(self, key: str) -> bool:
        if key in self._seen:
            self._seen.move_to_end(key)
            return True
        return False

    def _mark_seen(self, key: str) -> None:
        self._seen[key] = None
        self._seen.move_to_end(key)
        while len(self._seen) > self._lru_size:
            self._seen.popitem(last=False)

    async def start(self) -> None:
        for consumer in self.consumers:
            try:
                await consumer.start()
            except Exception as exc:
                logger.error("consumer.start.failed", bus=consumer.name, error=str(exc))

    async def stop(self) -> None:
        for consumer in self.consumers:
            await consumer.stop()

    async def run(self, on_triage: TriageHandler) -> None:
        async def _deduped_handler(triage: TriageIn, bus: str) -> Any:
            key = str(triage.id)
            if self._is_seen(key):
                TRIAGE_DUPLICATE_TOTAL.labels(bus=bus).inc()
                logger.info("s6.consume.duplicate", bus=bus, triage_result_id=key)
                return None
            result = await on_triage(triage, bus)
            self._mark_seen(key)
            return result

        if not self.consumers:
            return
        await asyncio.gather(*(consumer.run(_deduped_handler) for consumer in self.consumers))
