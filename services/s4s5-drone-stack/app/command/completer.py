"""S5 Auto-Completer: calls S3 /complete when all dispatched drones arrive."""

from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.command.dispatcher import refresh_active_missions_gauge
from app.metrics import MISSIONS_AUTO_COMPLETED_TOTAL
from app.models import DispatchOrder
from app.telemetry.drone_registry import set_drones_status

logger = structlog.get_logger(__name__)


async def auto_complete_mission(
    order: DispatchOrder,
    session: AsyncSession,
    *,
    s3_client: Any,
    reason: str = "drones_arrived",
) -> bool:
    """Invoke S3 /complete, mark order completed, and release drones back to idle."""
    ok = await s3_client.complete_mission(order.mission_id, reason)
    if not ok:
        logger.warning(
            "s45.command.auto_complete_skipped",
            mission_id=str(order.mission_id),
            order_status=order.status,
        )
        return False

    now = datetime.now(UTC)
    order.status = "completed"
    order.completed_at = now
    await set_drones_status(session, list(order.drone_ids or []), "idle")
    await session.commit()
    MISSIONS_AUTO_COMPLETED_TOTAL.inc()
    await refresh_active_missions_gauge(session)
    logger.info(
        "s45.command.auto_completed",
        mission_id=str(order.mission_id),
        dispatch_order_id=str(order.id),
    )
    return True
