"""No-op Consumer for tests and disabled bus mode."""

from app.consumers.base import DispatchHandler


class NullConsumer:
    name: str = "null"

    def __init__(self) -> None:
        self.is_running: bool = False

    def status(self) -> str:
        return "disabled"

    async def start(self) -> None:
        self.is_running = False

    async def stop(self) -> None:
        self.is_running = False

    async def run(self, on_dispatch: DispatchHandler) -> None:
        return None
