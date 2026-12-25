"""No-op Publisher for tests and explicit opt-out mode."""

from typing import Any


class NullPublisher:
    name: str = "null"
    topic: str = "null"

    def is_healthy(self) -> bool:
        return True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def publish(self, event: dict[str, Any]) -> None:
        return None
