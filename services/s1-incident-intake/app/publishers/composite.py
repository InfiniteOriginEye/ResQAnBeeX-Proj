"""Composite fan-out publisher with strict all-or-fail per-row semantics."""

from collections.abc import Sequence
from typing import Any

from app.publishers.base import Publisher


class BusPublishError(Exception):
    """Raised when an enabled bus fails during sequential composite fan-out."""

    def __init__(self, bus: str, error: str) -> None:
        self.bus = bus
        self.error = error
        super().__init__(f"{bus}: {error}")


class CompositePublisher:
    """Publishes sequentially to all enabled buses (e.g. NATS then Kafka).

    Trade-off (§4.2): If ANY enabled bus raises, publish() raises so the outbox
    sweeper retries the ENTIRE row next sweep and keeps `published_at` NULL.
    A NATS-only outage during `both` mode therefore blocks Kafka as well.
    Downstream NATS and Kafka consumers must be idempotent on `incident_id`.
    """

    name: str = "composite"
    topic: str = "composite"

    def __init__(self, publishers: Sequence[Publisher]) -> None:
        self.publishers: list[Publisher] = list(publishers)

    @property
    def bus_names(self) -> list[str]:
        return [p.name for p in self.publishers]

    def is_healthy(self) -> bool:
        return all(p.is_healthy() for p in self.publishers)

    def bus_statuses(self) -> dict[str, str]:
        by_name = {p.name: p for p in self.publishers}
        statuses: dict[str, str] = {}
        for bus_name in ("nats", "kafka"):
            pub = by_name.get(bus_name)
            if pub is None:
                statuses[bus_name] = "disabled"
            else:
                statuses[bus_name] = "ok" if pub.is_healthy() else "down"
        return statuses

    async def start(self) -> None:
        for pub in self.publishers:
            await pub.start()

    async def stop(self) -> None:
        for pub in self.publishers:
            await pub.stop()

    async def publish(self, event: dict[str, Any]) -> None:
        for pub in self.publishers:
            try:
                await pub.publish(event)
            except Exception as exc:
                raise BusPublishError(bus=pub.name, error=str(exc)) from exc
