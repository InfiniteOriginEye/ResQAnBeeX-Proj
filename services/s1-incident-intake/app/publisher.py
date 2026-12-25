"""Publisher protocol and Phase 1 NullPublisher stub (bus-agnostic)."""

from typing import Any, Protocol


class EventPublisher(Protocol):
    async def publish(self, event_type: str, payload: dict[str, Any]) -> None: ...


class NullPublisher:
    """No-op publisher used in Phase 1 before Phase 2 wires NATS/Kafka outbox publishing."""

    async def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        return None
