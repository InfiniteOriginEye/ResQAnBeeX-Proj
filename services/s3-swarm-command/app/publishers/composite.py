"""Composite fan-out publisher with strict all-or-fail per-row semantics."""

from collections.abc import Sequence
from typing import Any

from app.publishers.base import Publisher


class BusPublishError(Exception):
    def __init__(self, bus: str, error: str) -> None:
        self.bus = bus
        self.error = error
        super().__init__(f"{bus}: {error}")


class CompositePublisher:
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

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None:
        for pub in self.publishers:
            try:
                await pub.publish(
                    event,
                    topic_override=topic_override,
                    partition_key=partition_key,
                )
            except Exception as exc:
                raise BusPublishError(bus=pub.name, error=str(exc)) from exc
