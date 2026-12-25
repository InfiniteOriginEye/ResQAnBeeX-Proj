"""Offline deterministic training pipeline for S9 GradientBoostingClassifier.

Usage:
    python -m app.ml.training [--output-dir ml/] [--evaluate-only]
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import joblib
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from app.config import SERVICE_ROOT
from app.ml.evaluation import evaluate_pipeline
from app.ml.features import (
    CATEGORICAL_COLUMNS,
    KEYWORD_VOCABULARY,
    NUMERIC_COLUMNS,
    REGIONS,
    expand_keyword_columns,
)
from app.triage.rules import load_triage_rules

REQUIRED_COLUMNS = (
    "incident_type",
    "severity",
    "source",
    "channel",
    "hour_of_day",
    "day_of_week",
    "affected_people_estimate",
    "description_keywords",
    "region",
    "label",
)


def _validate_dataframe(df: pd.DataFrame) -> None:
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Training CSV missing required columns: {missing}")
    critical = [c for c in REQUIRED_COLUMNS if c != "description_keywords"]
    if df[critical].isna().any().any():
        raise ValueError("Training CSV contains NaN values in critical columns")


def _build_pipeline(vocab: list[str], seed: int) -> Pipeline:
    kw_cols = [f"kw_{tok}" for tok in vocab]
    preprocessor = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore"), list(CATEGORICAL_COLUMNS)),
            ("num", StandardScaler(), list(NUMERIC_COLUMNS)),
            ("kw", "passthrough", kw_cols),
        ]
    )
    return Pipeline(
        steps=[
            ("preproc", preprocessor),
            (
                "clf",
                GradientBoostingClassifier(
                    n_estimators=50,
                    max_depth=3,
                    random_state=seed,
                ),
            ),
        ]
    )


def run_training(
    *,
    data_path: Path,
    output_dir: Path,
    rules_path: Path,
    seed: int = 42,
    min_accuracy: float = 0.85,
    evaluate_only: bool = False,
) -> tuple[dict, bool]:
    df = pd.read_csv(data_path)
    _validate_dataframe(df)
    rules = load_triage_rules(rules_path)
    vocab = list(KEYWORD_VOCABULARY)

    df_train, df_test = train_test_split(
        df,
        test_size=0.2,
        stratify=df["label"],
        random_state=seed,
    )

    model_path = output_dir / "model.joblib"
    meta_path = output_dir / "model_meta.json"

    if evaluate_only:
        pipeline = joblib.load(model_path)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        vocab = list(meta.get("keyword_vocabulary", vocab))
    else:
        x_train = expand_keyword_columns(df_train.drop(columns=["label"]), vocab)
        y_train = df_train["label"]
        pipeline = _build_pipeline(vocab, seed)
        pipeline.fit(x_train, y_train)

    metrics = evaluate_pipeline(pipeline, df_test, df_test["label"], vocab, rules)
    label_dist = {str(k): int(v) for k, v in df["label"].value_counts().sort_index().items()}

    meta_out = {
        "version": "1.0",
        "trained_at": datetime.now(UTC).isoformat(),
        "sklearn_version": sklearn.__version__,
        "seed": seed,
        "training_rows": int(len(df_train)),
        "test_rows": int(len(df_test)),
        "total_rows": int(len(df)),
        "label_distribution": label_dist,
        "keyword_vocabulary": vocab,
        "regions": list(REGIONS),
        "metrics": metrics,
    }

    if not evaluate_only:
        output_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(pipeline, model_path)
        meta_path.write_text(json.dumps(meta_out, indent=2), encoding="utf-8")

    passed = metrics["accuracy"] >= min_accuracy
    return meta_out, passed


def main() -> int:
    parser = argparse.ArgumentParser(description="Train or evaluate S9 ML triage classifier")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=SERVICE_ROOT / "ml",
        help="Directory containing training_data.csv and model artifacts",
    )
    parser.add_argument("--data-path", type=Path, default=None)
    parser.add_argument(
        "--rules-path", type=Path, default=SERVICE_ROOT / "config" / "triage_rules.yaml"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-accuracy", type=float, default=0.85)
    parser.add_argument("--evaluate-only", action="store_true")
    args = parser.parse_args()

    data_path = args.data_path or (args.output_dir / "training_data.csv")
    meta, passed = run_training(
        data_path=data_path,
        output_dir=args.output_dir,
        rules_path=args.rules_path,
        seed=args.seed,
        min_accuracy=args.min_accuracy,
        evaluate_only=args.evaluate_only,
    )
    m = meta["metrics"]
    print(
        f"Rows: total={meta['total_rows']} train={meta['training_rows']} test={meta['test_rows']}"
    )
    print(f"sklearn: {meta['sklearn_version']}")
    print(f"ML accuracy:      {m['accuracy']:.4f}")
    print(f"Rules baseline:   {m['rules_baseline_accuracy']:.4f}")
    print(f"Hybrid accuracy:  {m['hybrid_accuracy']:.4f}")
    print(f"Delta vs rules:   {m['accuracy'] - m['rules_baseline_accuracy']:+.4f}")
    print("Per-class:")
    for label, stats in m["per_class"].items():
        print(
            f"  {label:8s} P={stats['precision']:.3f} R={stats['recall']:.3f} "
            f"F1={stats['f1']:.3f} (n={stats['support']})"
        )
    print(f"Confusion matrix {m['confusion_matrix_labels']}: {m['confusion_matrix']}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
