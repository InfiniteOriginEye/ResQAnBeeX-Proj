"""Evaluation helpers comparing ML classifier, deterministic rules, and hybrid merge."""

import asyncio
from typing import Any

import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

from app.ml.features import expand_keyword_columns
from app.triage.engine import TriageEngine
from app.triage.rules import LEVEL_ORDER, LEVEL_RANK, TriageRules


def _max_level(a: str, b: str) -> str:
    return a if LEVEL_RANK.get(a, 0) >= LEVEL_RANK.get(b, 0) else b


def evaluate_rules_on_df(df: pd.DataFrame, rules: TriageRules) -> list[str]:
    """Run deterministic rules engine on a labeled DataFrame and return predicted levels."""
    engine = TriageEngine(rules)

    async def _run_all() -> list[str]:
        preds: list[str] = []
        for idx, row in df.iterrows():
            result = await engine.run(
                {
                    "id": f"00000000-0000-0000-0000-{int(idx) % 10**12:012d}",
                    "incident_type": row["incident_type"],
                    "severity": row["severity"],
                    "is_recent": False,
                    "metadata_json": {
                        "affected_people_estimate": int(row["affected_people_estimate"])
                    },
                }
            )
            preds.append(result["triage_level"])
        return preds

    return asyncio.run(_run_all())


def evaluate_pipeline(
    pipeline: Any,
    df_test: pd.DataFrame,
    y_test: pd.Series,
    vocab: list[str],
    rules: TriageRules,
) -> dict[str, Any]:
    """Compute ML accuracy, rules baseline accuracy, hybrid accuracy, F1, and confusion matrix."""
    x_test = expand_keyword_columns(
        df_test.drop(columns=["label"], errors="ignore"),
        vocab,
    )
    ml_preds = [str(p) for p in pipeline.predict(x_test)]
    y_true = [str(y) for y in y_test]
    rules_preds = evaluate_rules_on_df(df_test, rules)
    hybrid_preds = [_max_level(r, m) for r, m in zip(rules_preds, ml_preds, strict=True)]

    report = classification_report(
        y_true,
        ml_preds,
        labels=list(LEVEL_ORDER),
        output_dict=True,
        zero_division=0,
    )
    cm = confusion_matrix(y_true, ml_preds, labels=list(LEVEL_ORDER)).tolist()

    per_class = {
        label: {
            "precision": round(float(report[label]["precision"]), 4),
            "recall": round(float(report[label]["recall"]), 4),
            "f1": round(float(report[label]["f1-score"]), 4),
            "support": int(report[label]["support"]),
        }
        for label in LEVEL_ORDER
    }

    return {
        "accuracy": round(float(accuracy_score(y_true, ml_preds)), 4),
        "rules_baseline_accuracy": round(float(accuracy_score(y_true, rules_preds)), 4),
        "hybrid_accuracy": round(float(accuracy_score(y_true, hybrid_preds)), 4),
        "per_class": per_class,
        "confusion_matrix_labels": list(LEVEL_ORDER),
        "confusion_matrix": cm,
    }
