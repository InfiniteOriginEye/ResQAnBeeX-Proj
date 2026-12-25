"""Retrain S9 ML triage classifier into a new version directory with conditional promotion.

Usage:
    python scripts/ml_retrain.py --version v1.1 [--no-promote] [--dry-run] [--seed 42]
"""

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import click

ROOT = Path(__file__).resolve().parents[1]
S9_ROOT = ROOT / "services" / "s9-ai-triage"
if str(S9_ROOT) not in sys.path:
    sys.path.insert(0, str(S9_ROOT))

VERSION_RE = re.compile(r"^v\d+\.\d+$")
MIN_ACCURACY = float(os.getenv("S9_ML_MIN_ACCURACY", "0.85"))
PROMOTION_MARGIN = 0.01


@click.command()
@click.option("--version", required=True, help="Target version ID (format: vX.Y)")
@click.option("--no-promote", is_flag=True, help="Save version without updating current_version.txt")
@click.option("--dry-run", is_flag=True, help="Train and evaluate in temp dir without saving files")
@click.option("--use-recent", default=0, type=int, help="Reserved flag (not enabled in v1.0)")
@click.option("--seed", default=42, type=int, show_default=True)
def main(version: str, no_promote: bool, dry_run: bool, use_recent: int, seed: int) -> None:
    if not VERSION_RE.match(version):
        click.echo(f"ERROR: Invalid version format {version!r} (expected vX.Y)", err=True)
        sys.exit(1)

    ml_dir = S9_ROOT / "ml"
    data_path = ml_dir / "training_data.csv"
    rules_path = S9_ROOT / "config" / "triage_rules.yaml"
    target_dir = ml_dir / "versions" / version
    version_file = ml_dir / "current_version.txt"

    if use_recent > 0:
        click.echo("NOTE: --use-recent is reserved for future use and skipped in v1.0.")

    if not dry_run and target_dir.exists():
        click.echo(f"ERROR: Version {version} already exists at {target_dir}", err=True)
        sys.exit(3)

    if not data_path.is_file():
        click.echo(f"ERROR: Training data not found: {data_path}", err=True)
        sys.exit(1)

    current_version = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else ""
    current_acc = 0.0
    if current_version:
        cur_meta_path = ml_dir / "versions" / current_version / "model_meta.json"
        if cur_meta_path.is_file():
            cur_meta = json.loads(cur_meta_path.read_text(encoding="utf-8"))
            current_acc = float(cur_meta.get("metrics", {}).get("accuracy", 0.0))

    from app.ml.training import run_training

    try:
        if dry_run:
            with tempfile.TemporaryDirectory() as tmp:
                meta, _passed = run_training(
                    data_path=data_path,
                    output_dir=Path(tmp),
                    rules_path=rules_path,
                    seed=seed,
                    min_accuracy=MIN_ACCURACY,
                    evaluate_only=False,
                )
        else:
            meta, _passed = run_training(
                data_path=data_path,
                output_dir=target_dir,
                rules_path=rules_path,
                seed=seed,
                min_accuracy=MIN_ACCURACY,
                evaluate_only=False,
            )
            meta["version"] = version
            (target_dir / "model_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            shutil.copy2(data_path, target_dir / "training_data.csv")
    except ValueError as exc:
        click.echo(f"ERROR: Validation failed: {exc}", err=True)
        sys.exit(1)
    except Exception as exc:
        click.echo(f"ERROR: Training failed: {exc}", err=True)
        sys.exit(2)

    new_acc = float(meta["metrics"]["accuracy"])
    click.echo(
        f"Trained {version}: accuracy={new_acc:.4f} (current={current_version or 'none'} "
        f"accuracy={current_acc:.4f}, min={MIN_ACCURACY:.2f})"
    )

    if dry_run:
        click.echo("DRY RUN: no files written.")
        return

    threshold = current_acc + PROMOTION_MARGIN
    if new_acc >= threshold and new_acc >= MIN_ACCURACY:
        if no_promote:
            click.echo(f"SAVED (--no-promote): {version} meets threshold ({new_acc:.4f} >= {threshold:.4f})")
        else:
            version_file.write_text(version + "\n", encoding="utf-8")
            click.echo(f"PROMOTED: {version} (accuracy {new_acc:.4f} >= {current_acc:.4f} + {PROMOTION_MARGIN})")
    else:
        click.echo(
            f"SAVED BUT NOT PROMOTED: {version} (accuracy {new_acc:.4f}, "
            f"current {current_acc:.4f} + {PROMOTION_MARGIN} = {threshold:.4f})"
        )


if __name__ == "__main__":
    main()
