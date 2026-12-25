"""CI gate evaluating the shipped ML model artifact against rules baseline."""

import json
from pathlib import Path

from app.config import SERVICE_ROOT
from app.ml.training import run_training
from app.ml.versioning import resolve_model_paths


def test_ml_model_evaluation_gate():
    ml_dir: Path = SERVICE_ROOT / "ml"
    data_path = ml_dir / "training_data.csv"
    model_path, meta_path = resolve_model_paths()
    rules_path = SERVICE_ROOT / "config" / "triage_rules.yaml"

    assert data_path.is_file(), "ml/training_data.csv missing"
    assert model_path.is_file(), f"Model missing: {model_path}"
    assert meta_path.is_file(), f"Meta missing: {meta_path}"

    meta, passed = run_training(
        data_path=data_path,
        output_dir=model_path.parent,
        rules_path=rules_path,
        seed=42,
        min_accuracy=0.85,
        evaluate_only=True,
    )
    m = meta["metrics"]
    print(
        f"\n[ML GATE] ml_accuracy={m['accuracy']:.4f} "
        f"rules_baseline={m['rules_baseline_accuracy']:.4f} "
        f"hybrid={m['hybrid_accuracy']:.4f} "
        f"delta={m['accuracy'] - m['rules_baseline_accuracy']:+.4f}"
    )
    for label, stats in m["per_class"].items():
        print(
            f"[ML GATE] {label:8s} P={stats['precision']:.3f} "
            f"R={stats['recall']:.3f} F1={stats['f1']:.3f} (n={stats['support']})"
        )

    assert passed and m["accuracy"] >= 0.85, f"ML accuracy below 0.85: {m['accuracy']}"
    assert (
        m["accuracy"] > m["rules_baseline_accuracy"]
    ), f"ML ({m['accuracy']}) must beat rules baseline ({m['rules_baseline_accuracy']})"
    for label, stats in m["per_class"].items():
        assert stats["f1"] >= 0.70, f"Class {label} F1 below 0.70: {stats['f1']}"

    # Saved metadata matches evaluate-only metrics
    saved = json.loads(meta_path.read_text(encoding="utf-8"))
    assert saved["metrics"]["accuracy"] == m["accuracy"]
