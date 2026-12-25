"""Bus-agnostic Publisher protocol supporting dynamic topic routing."""

from typing import Any, Protocol


class Publisher(Protocol):
    name: str
    topic: str

    def is_healthy(self) -> bool: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(
        self,
        event: dict[str, Any],
        topic_override: str | None = None,
        partition_key: str | None = None,
    ) -> None: ...
