"""Bus-agnostic EventPublisher protocol for S4/S5 flat JSON events."""

from typing import Any, Protocol


class EventPublisher(Protocol):
    name: str

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, topic: str, event: dict[str, Any]) -> None: ...
