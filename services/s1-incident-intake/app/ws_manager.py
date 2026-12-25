"""WebSocket ConnectionManager broadcasting `incident.ingested` events."""

from typing import Any

import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.metrics import WEBSOCKET_CONNECTIONS_GAUGE

logger = structlog.get_logger(__name__)


class ConnectionManager:
    """Tracks connected WebSocket clients and drops dead connections on send failure."""

    def __init__(self) -> None:
        self._connections: list[WebSocket] = []

    @property
    def active_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.append(websocket)
        WEBSOCKET_CONNECTIONS_GAUGE.set(len(self._connections))

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self._connections:
            self._connections.remove(websocket)
        WEBSOCKET_CONNECTIONS_GAUGE.set(len(self._connections))

    async def broadcast(self, event_name: str, data: dict[str, Any]) -> None:
        message = {"event": event_name, "data": data}
        stale: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(message)
            except Exception as exc:
                logger.warning("ws.broadcast.dropped", error=str(exc))
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)


router = APIRouter()


@router.websocket("/ws/incidents")
async def incidents_websocket(websocket: WebSocket) -> None:
    manager: ConnectionManager = websocket.app.state.ws_manager
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
