"""Bus-agnostic Publisher protocol."""

from typing import Any, Protocol


class Publisher(Protocol):
    name: str
    topic: str

    def is_healthy(self) -> bool: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, event: dict[str, Any]) -> None: ...
