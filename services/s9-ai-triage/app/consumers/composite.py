"""Composite consumer fanning in from Kafka/NATS with bounded LRU deduplication."""

import asyncio
from collections import OrderedDict
from collections.abc import Sequence
from typing import Any

import structlog

from app.consumers.base import Consumer, IncidentHandler
from app.metrics import INCIDENTS_DUPLICATE_TOTAL

logger = structlog.get_logger(__name__)


class CompositeConsumer:
    """Runs multiple bus consumers concurrently, deduping by incident_id (LRU=1000)."""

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
        result: dict[str, str] = {}
        for bus_name in ("kafka", "nats"):
            consumer = by_name.get(bus_name)
            if consumer is None:
                result[bus_name] = "disabled"
            else:
                result[bus_name] = consumer.status()
        return result

    def _is_seen(self, incident_id: str) -> bool:
        if incident_id in self._seen:
            self._seen.move_to_end(incident_id)
            return True
        return False

    def _mark_seen(self, incident_id: str) -> None:
        self._seen[incident_id] = None
        self._seen.move_to_end(incident_id)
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

    async def run(self, on_incident: IncidentHandler) -> None:
        async def _deduped_handler(incident: dict[str, Any], bus: str) -> Any:
            inc_id = str(incident.get("id", ""))
            if inc_id and self._is_seen(inc_id):
                INCIDENTS_DUPLICATE_TOTAL.labels(bus=bus).inc()
                logger.info("s9.consume.duplicate", bus=bus, incident_id=inc_id)
                return None
            result = await on_incident(incident, bus)
            if inc_id:
                self._mark_seen(inc_id)
            return result

        if not self.consumers:
            return
        await asyncio.gather(*(consumer.run(_deduped_handler) for consumer in self.consumers))
