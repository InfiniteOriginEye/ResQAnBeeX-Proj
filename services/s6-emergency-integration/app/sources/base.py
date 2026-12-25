"""Protocols for pluggable resource inventory and hazard data sources."""

from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Hazard, Resource


class ResourceSource(Protocol):
    async def list_available_resources(self, session: AsyncSession) -> list[Resource]: ...


class HazardSource(Protocol):
    async def list_active_hazards(self, session: AsyncSession) -> list[Hazard]: ...
