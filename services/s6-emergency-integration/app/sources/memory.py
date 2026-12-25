"""PostgreSQL-backed source adapters reading YAML-seeded resources and hazards."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Hazard, Resource


class MemoryResourceSource:
    """Returns only resources currently marked `available` from local DB."""

    async def list_available_resources(self, session: AsyncSession) -> list[Resource]:
        rows = await session.scalars(select(Resource).where(Resource.availability == "available"))
        return list(rows.all())


class MemoryHazardSource:
    """Returns active hazards from local DB."""

    async def list_active_hazards(self, session: AsyncSession) -> list[Hazard]:
        rows = await session.scalars(select(Hazard))
        return list(rows.all())
