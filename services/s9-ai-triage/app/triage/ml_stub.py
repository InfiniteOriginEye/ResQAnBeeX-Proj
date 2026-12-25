"""Pluggable ML triage hook scaffold (Phase 4 returns None; Phase 5 loads real model)."""

from typing import Any


class MLTriageHook:
    """Phase 5 will plug in a real model. Phase 4 returns None."""

    async def classify(self, incident: dict[str, Any]) -> dict[str, Any] | None:
        return None
