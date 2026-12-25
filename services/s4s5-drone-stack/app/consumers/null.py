"""Null consumer for test/standalone modes."""

from app.consumers.base import EventHandler


class NullConsumer:
    name: str = "null"

    def status(self) -> str:
        return "disabled"

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def run(self, on_event: EventHandler) -> None:
        return None
