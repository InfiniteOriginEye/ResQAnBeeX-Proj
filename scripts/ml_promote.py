"""Promote or roll back S9 ML model pointer to an existing version.

Usage:
    python scripts/ml_promote.py --version v1.0 [--force]
"""

import json
import os
import sys
from pathlib import Path

import click
import httpx

ROOT = Path(__file__).resolve().parents[1]
S9_ROOT = ROOT / "services" / "s9-ai-triage"
ML_DIR = S9_ROOT / "ml"


@click.command()
@click.option("--version", required=True, help="Existing version in ml/versions/")
@click.option("--force", is_flag=True, help="Suppress accuracy downgrade warning")
def main(version: str, force: bool) -> None:
    target_dir = ML_DIR / "versions" / version
    model_path = target_dir / "model.joblib"
    meta_path = target_dir / "model_meta.json"
    version_file = ML_DIR / "current_version.txt"

    if not target_dir.is_dir() or not model_path.is_file() or not meta_path.is_file():
        click.echo(f"ERROR: Version {version} missing or incomplete under {target_dir}", err=True)
        sys.exit(1)

    current = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else "none"
    target_acc = float(json.loads(meta_path.read_text(encoding="utf-8")).get("metrics", {}).get("accuracy", 0.0))
    current_acc = 0.0
    if current != "none":
        cur_meta = ML_DIR / "versions" / current / "model_meta.json"
        if cur_meta.is_file():
            current_acc = float(json.loads(cur_meta.read_text(encoding="utf-8")).get("metrics", {}).get("accuracy", 0.0))

    click.echo(f"Rolling back / switching from {current} ({current_acc:.4f}) to {version} ({target_acc:.4f})")
    if not force and target_acc < current_acc:
        click.echo("WARNING: target version accuracy is lower than current version (proceeding).")

    version_file.write_text(version + "\n", encoding="utf-8")
    click.echo("Switched pointer. Restart S9 to apply.")

    s9_url = os.getenv("S9_BASE_URL")
    s9_key = os.getenv("S9_API_KEY", "dev-key-change-me")
    if s9_url:
        try:
            r = httpx.post(
                f"{s9_url.rstrip('/')}/api/v1/admin/ml/switch",
                params={"version": version},
                headers={"X-API-Key": s9_key},
                timeout=5.0,
            )
            click.echo(f"S9 admin switch confirmed: HTTP {r.status_code}")
        except httpx.HTTPError as exc:
            click.echo(f"NOTE: S9 unreachable ({exc}); pointer file updated locally.")


if __name__ == "__main__":
    main()
