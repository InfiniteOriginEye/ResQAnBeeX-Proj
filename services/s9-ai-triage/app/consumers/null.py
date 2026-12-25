"""No-op Consumer for tests and explicit opt-out mode."""

from app.consumers.base import IncidentHandler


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

    async def run(self, on_incident: IncidentHandler) -> None:
        return None
