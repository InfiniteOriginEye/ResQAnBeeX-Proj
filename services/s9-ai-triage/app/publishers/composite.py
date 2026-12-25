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
    """Publishes flat TriageResult sequentially to all enabled buses (all-or-fail per row)."""

    name: str = "composite"
    topic: str = "composite"

    def __init__(self, publishers: Sequence[Publisher]) -> None:
        self.publishers: list[Publisher] = list(publishers)

    @property
    def bus_names(self) -> list[str]:
        return [p.name for p in self.publishers]

    def is_healthy(self) -> bool:
        return all(p.is_healthy() for p in self.publishers)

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
