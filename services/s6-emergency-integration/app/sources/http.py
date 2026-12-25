"""Phase 6+ stub HTTP adapters for external emergency data integrations (not wired in Phase 5)."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Hazard, Resource


class HTTPResourceSource:
    """Phase 6+ placeholder for live external resource inventory APIs (ERSS/NDMA/SDMA)."""

    async def list_available_resources(self, session: AsyncSession) -> list[Resource]:
        raise NotImplementedError(
            "HTTPResourceSource is a Phase 6+ stub; use S6_RESOURCE_SOURCE_MODE=memory in Phase 5."
        )


class HTTPHazardSource:
    """Phase 6+ placeholder for live external hazard feeds (IMD/CWC/SACHET)."""

    async def list_active_hazards(self, session: AsyncSession) -> list[Hazard]:
        raise NotImplementedError(
            "HTTPHazardSource is a Phase 6+ stub; use S6_HAZARD_SOURCE_MODE=memory in Phase 5."
        )
