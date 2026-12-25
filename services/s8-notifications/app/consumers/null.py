"""No-op consumer used in null event bus mode and isolated tests."""

from app.consumers.base import EventHandler


class NullConsumer:
    name: str = "null"

    def __init__(self) -> None:
        self.is_running = False

    def status(self) -> str:
        return "disabled"

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def run(self, on_event: EventHandler) -> None:
        return None
