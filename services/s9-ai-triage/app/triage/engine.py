"""Triage engine orchestrating deterministic YAML rules and optional ML hook."""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog

from app.metrics import ML_RULES_AGREEMENT_TOTAL
from app.triage.ml_stub import MLTriageHook
from app.triage.rules import LEVEL_ORDER, LEVEL_RANK, TriageRules

logger = structlog.get_logger(__name__)

TIER_ASSET_SUGGESTIONS: dict[str, tuple[str, ...]] = {
    "local": ("local_response_team",),
    "district": ("district_eoc_unit",),
    "state": ("sdma_task_force", "state_relief_column"),
    "national": ("ndrf_battalion", "national_air_support"),
}


def _bump_level(level: str, steps: int = 1) -> str:
    idx = LEVEL_RANK.get(level.upper(), 1)
    return LEVEL_ORDER[min(len(LEVEL_ORDER) - 1, idx + steps)]


def _max_level(level_a: str, level_b: str) -> str:
    return (
        level_a
        if LEVEL_RANK.get(level_a.upper(), 0) >= LEVEL_RANK.get(level_b.upper(), 0)
        else level_b
    )


def _clamp_score(score: int) -> int:
    return max(0, min(100, int(score)))


class TriageEngine:
    """Combines deterministic rule evaluation with raise-only ML hook output."""

    def __init__(self, rules: TriageRules, ml_hook: Any | None = None) -> None:
        self.rules = rules
        self.ml_hook: Any = ml_hook if ml_hook is not None else MLTriageHook()

    def set_ml_hook(self, ml_hook: Any) -> None:
        """Replace the active ML hook (e.g., after lifespan model loading or in tests)."""
        self.ml_hook = ml_hook

    async def run(self, incident: dict[str, Any]) -> dict[str, Any]:
        incident_id = incident["id"]
        if isinstance(incident_id, str):
            incident_id = uuid.UUID(incident_id)

        incident_type = str(incident.get("incident_type", "other"))
        incoming_severity = str(incident.get("severity", "low")).strip().lower()
        is_recent = bool(incident.get("is_recent", False))
        metadata = incident.get("metadata_json") or {}
        raw_affected = (
            metadata.get("affected_people_estimate", 0) if isinstance(metadata, dict) else 0
        )
        try:
            affected_people = max(0, int(raw_affected or 0))
        except (TypeError, ValueError):
            affected_people = 0

        rule_key, rule = self.rules.match(incident_type)

        # Modifiers: severity floor + recency boost + highest matching affected threshold
        score = rule.priority_base
        score += self.rules.modifiers.severity_floor.get(incoming_severity, 0)
        if is_recent:
            score += self.rules.modifiers.recent_boost

        bumped_by_affected = False
        best_threshold = None
        for threshold in self.rules.modifiers.affected_people_thresholds:
            if affected_people >= threshold.min_people:
                best_threshold = threshold
        if best_threshold is not None:
            score += best_threshold.boost
            bumped_by_affected = best_threshold.triage_level_bump

        priority_score = _clamp_score(score)

        # Triage level: max(rule, incoming severity), bumped if affected threshold matched
        triage_level = _max_level(rule.triage_level, incoming_severity.upper())
        if bumped_by_affected:
            triage_level = _bump_level(triage_level, steps=1)

        # Midpoint counts unless bumped by affected people threshold (then max)
        if bumped_by_affected:
            drones = rule.drones_max
            personnel = rule.personnel_max
        else:
            drones = (rule.drones_min + rule.drones_max) // 2
            personnel = (rule.personnel_min + rule.personnel_max) // 2

        equipment = list(rule.equipment)
        response_tier = rule.response_tier
        estimated_response_minutes = rule.estimated_response_minutes
        suggested_assets = list(equipment) + list(TIER_ASSET_SUGGESTIONS.get(response_tier, ()))
        triage_method = "rules"
        ml_confidence: float | None = None

        # Optional ML hook (Phase 15: raise-only merge; agree/lower/skip stays "rules")
        ml_override = await self.ml_hook.classify(incident)
        if isinstance(ml_override, dict) and ml_override:
            rules_level = triage_level
            rules_score = priority_score
            raised = False
            saw_level = False
            saw_score = False
            level_result: str | None = None

            if "triage_level" in ml_override and ml_override["triage_level"]:
                ml_level = str(ml_override["triage_level"]).strip().upper()
                if ml_level in LEVEL_RANK:
                    saw_level = True
                    ml_rank = LEVEL_RANK[ml_level]
                    rules_rank = LEVEL_RANK[rules_level]
                    if ml_rank > rules_rank:
                        triage_level = ml_level
                        raised = True
                        level_result = "ml_higher"
                        logger.info(
                            "s9.ml.raised_triage_level",
                            incident_id=str(incident_id),
                            rules_level=rules_level,
                            ml_level=ml_level,
                            confidence=ml_override.get("confidence"),
                        )
                    elif ml_rank < rules_rank:
                        level_result = "ml_lower"
                        logger.debug(
                            "s9.ml.lower_rejected",
                            incident_id=str(incident_id),
                            rules_level=rules_level,
                            ml_level=ml_level,
                            confidence=ml_override.get("confidence"),
                        )
                    else:
                        level_result = "agree"

            if "priority_score" in ml_override and ml_override["priority_score"] is not None:
                saw_score = True
                ml_score = _clamp_score(int(ml_override["priority_score"]))
                if ml_score > rules_score:
                    priority_score = ml_score
                    raised = True

            if "response_tier" in ml_override and ml_override["response_tier"]:
                response_tier = str(ml_override["response_tier"]).strip().lower()
                suggested_assets = list(equipment) + list(
                    TIER_ASSET_SUGGESTIONS.get(response_tier, ())
                )

            if (
                "estimated_response_minutes" in ml_override
                and ml_override["estimated_response_minutes"] is not None
            ):
                estimated_response_minutes = max(1, int(ml_override["estimated_response_minutes"]))

            if raised:
                requested_method = str(ml_override.get("triage_method") or "hybrid")
                triage_method = (
                    requested_method if requested_method in {"ml", "hybrid"} else "hybrid"
                )
                raw_conf = ml_override.get("confidence")
                ml_confidence = float(raw_conf) if raw_conf is not None else None
            else:
                triage_method = "rules"
                ml_confidence = None

            if level_result is not None:
                ML_RULES_AGREEMENT_TOTAL.labels(result=level_result).inc()
            elif saw_score:
                ML_RULES_AGREEMENT_TOTAL.labels(result="ml_higher" if raised else "ml_lower").inc()
            elif not saw_level:
                ML_RULES_AGREEMENT_TOTAL.labels(result="ml_skipped").inc()
        else:
            ML_RULES_AGREEMENT_TOTAL.labels(result="ml_skipped").inc()

        return {
            "id": uuid.uuid4(),
            "incident_id": incident_id,
            "triage_level": triage_level,
            "response_tier": response_tier,
            "priority_score": priority_score,
            "estimated_response_minutes": estimated_response_minutes,
            "resource_requirements": {
                "drones": drones,
                "personnel": personnel,
                "equipment": equipment,
            },
            "suggested_assets": suggested_assets,
            "triage_method": triage_method,
            "rule_matched": rule_key,
            "ml_confidence": ml_confidence,
            "triaged_at": datetime.now(UTC),
        }
