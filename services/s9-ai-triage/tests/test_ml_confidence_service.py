"""Tests verifying ml_confidence persistence across rules, hybrid, and ml triage methods."""

import uuid
from pathlib import Path
from typing import Any

from app.db import Base, create_engine_and_sessionmaker
from app.service import process_incident
from app.triage import TriageEngine, load_triage_rules


class _StaticHook:
    def __init__(self, response: dict[str, Any] | None) -> None:
        self._response = response

    async def classify(self, _incident: dict[str, Any]) -> dict[str, Any] | None:
        return self._response


async def test_service_stores_ml_confidence_for_hybrid_ml_and_null_for_rules(
    tmp_path: Path, rules_path: Path
) -> None:
    engine_db, sf = create_engine_and_sessionmaker(
        f"sqlite+aiosqlite:///{(tmp_path / 'conf.db').as_posix()}"
    )
    async with engine_db.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    rules = load_triage_rules(rules_path)
    try:
        # 1. rules only -> ml_confidence is None
        async with sf() as session:
            r_rules = await process_incident(
                {"id": uuid.uuid4(), "incident_type": "other", "severity": "low"},
                session,
                TriageEngine(rules=rules, ml_hook=_StaticHook(None)),
            )
        assert r_rules is not None and r_rules.triage_method == "rules"
        assert r_rules.ml_confidence is None

        # 2. hybrid raise -> ml_confidence stored
        async with sf() as session:
            r_hyb = await process_incident(
                {"id": uuid.uuid4(), "incident_type": "other", "severity": "low"},
                session,
                TriageEngine(
                    rules=rules,
                    ml_hook=_StaticHook({"triage_level": "CRITICAL", "confidence": 0.87}),
                ),
            )
        assert r_hyb is not None and r_hyb.triage_method == "hybrid"
        assert r_hyb.ml_confidence == 0.87

        # 3. explicit ml method raise -> ml_confidence stored
        async with sf() as session:
            r_ml = await process_incident(
                {"id": uuid.uuid4(), "incident_type": "other", "severity": "low"},
                session,
                TriageEngine(
                    rules=rules,
                    ml_hook=_StaticHook(
                        {"triage_level": "CRITICAL", "confidence": 0.92, "triage_method": "ml"}
                    ),
                ),
            )
        assert r_ml is not None and r_ml.triage_method == "ml"
        assert r_ml.ml_confidence == 0.92
    finally:
        await engine_db.dispose()
