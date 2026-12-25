"""ML model version pointer resolution, enumeration, and switching for S9."""

import json
import re
from pathlib import Path
from typing import Any

import structlog

from app.config import SERVICE_ROOT

logger = structlog.get_logger(__name__)

VERSION_FILE = SERVICE_ROOT / "ml" / "current_version.txt"
VERSIONS_DIR = SERVICE_ROOT / "ml" / "versions"
VERSION_PATTERN = re.compile(r"^v\d+\.\d+$")


def read_current_version(version_file: Path | None = None) -> str:
    """Return active version string (e.g., 'v1.0'). Raises if missing or empty."""
    vf = version_file if version_file is not None else VERSION_FILE
    if not vf.exists():
        raise FileNotFoundError(f"Version file not found: {vf}")
    version = vf.read_text(encoding="utf-8").strip()
    if not version:
        raise ValueError(f"Version file is empty: {vf}")
    return version


def resolve_model_paths(
    version: str | None = None,
    *,
    versions_dir: Path | None = None,
    version_file: Path | None = None,
) -> tuple[Path, Path]:
    """Return (model.joblib path, model_meta.json path) for given or current version."""
    resolved = version if version is not None else read_current_version(version_file)
    vdir = versions_dir if versions_dir is not None else VERSIONS_DIR
    base = vdir / resolved
    model_path = base / "model.joblib"
    meta_path = base / "model_meta.json"
    if not model_path.exists():
        raise FileNotFoundError(f"Model not found: {model_path}")
    if not meta_path.exists():
        raise FileNotFoundError(f"Meta not found: {meta_path}")
    return model_path, meta_path


def _version_sort_key(name: str) -> tuple[int, int, str]:
    m = re.match(r"^v(\d+)\.(\d+)$", name)
    if m:
        return (int(m.group(1)), int(m.group(2)), name)
    return (-1, -1, name)


def list_available_versions(versions_dir: Path | None = None) -> list[dict[str, Any]]:
    """Enumerate ml/versions/* directories sorted by version descending."""
    vdir = versions_dir if versions_dir is not None else VERSIONS_DIR
    results: list[dict[str, Any]] = []
    if not vdir.exists():
        return results
    for entry in sorted(vdir.iterdir(), key=lambda p: _version_sort_key(p.name), reverse=True):
        if not entry.is_dir():
            continue
        meta_file = entry / "model_meta.json"
        if not meta_file.exists():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception as exc:
            meta = {"error": str(exc)}
        results.append(
            {
                "version": entry.name,
                "meta": meta,
                "has_model": (entry / "model.joblib").exists(),
            }
        )
    return results


def set_current_version(
    version: str,
    *,
    versions_dir: Path | None = None,
    version_file: Path | None = None,
) -> None:
    """Validate version exists with model.joblib and update current_version.txt."""
    vdir = versions_dir if versions_dir is not None else VERSIONS_DIR
    vf = version_file if version_file is not None else VERSION_FILE
    target = vdir / version
    if not target.is_dir():
        raise FileNotFoundError(f"Version {version} not found")
    if not (target / "model.joblib").exists():
        raise ValueError(f"Version {version} missing model.joblib")
    vf.parent.mkdir(parents=True, exist_ok=True)
    vf.write_text(version + "\n", encoding="utf-8")
    logger.info("s9.ml.version_switched", version=version, note="restart_required")
