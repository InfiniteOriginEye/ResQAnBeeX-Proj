"""Report-only repository audit tool for ResQAnBeeX (Phase 24).

Usage:
    python scripts/audit_repo.py [--output docs/AUDIT.md] [--include-frontend] [--include-libs]
"""

import ast
import re
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import click

ROOT = Path(__file__).resolve().parents[1]

IGNORE_DIRS = {
    ".git",
    ".venv",
    "_legacy",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    "dist",
    "build",
    ".mypy_cache",
    ".ruff_cache",
    ".vscode",
    ".idea",
    "htmlcov",
    ".coverage",
}
SCAN_EXTS = {
    ".py",
    ".js",
    ".ts",
    ".html",
    ".css",
    ".yml",
    ".yaml",
    ".md",
    ".toml",
    ".txt",
    ".example",
    ".sh",
    ".json",
}
IGNORE_SUFFIXES = (".pyc", ".pyo", ".DS_Store", ".lock")
INTENTIONAL_STUBS = {
    "services/s6-emergency-integration/app/sources/http.py",
    "services/s1-incident-intake/app/publisher.py",
    "services/s1-incident-intake/app/publishers/null.py",
    "services/s1-incident-intake/app/consumers/null.py",
    "services/s9-ai-triage/app/publishers/null.py",
    "services/s9-ai-triage/app/consumers/null.py",
    "services/s9-ai-triage/app/ml/null_classifier.py",
    "services/s6-emergency-integration/app/publishers/null.py",
    "services/s6-emergency-integration/app/consumers/null.py",
    "services/s6-emergency-integration/app/consumers/fleet_state_consumer.py",
    "services/s3-swarm-command/app/publishers/null.py",
    "services/s3-swarm-command/app/consumers/null.py",
    "services/s8-notifications/app/consumers/null.py",
    "services/s10-analytics/app/consumers/null.py",
    "services/s4s5-drone-stack/app/consumers/null.py",
    "services/s4s5-drone-stack/app/publishers/bus.py",
    "scripts/webhook_receiver.py",
}
KNOWN_DEV_VALUES = {
    "dev-key-change-me",
    "dev-secret-change-me",
    "change-me-dev-api-key",
    "change-me-erss-hmac-secret",
    "resq",
    "shared-secret-for-s8-test",
    "test-secret",
    "changeme",
}
TODO_RE = re.compile(r"(?:#|//)\s*(TODO|FIXME|XXX|HACK)\b(.*)")
SECRET_LINE_RE = re.compile(r"([A-Za-z0-9_]*(?:KEY|SECRET|PASSWORD|TOKEN)[A-Za-z0-9_]*)\s*[:=]\s*[\"']?([^\s\"'#]+)[\"']?")
BAD_SECRET_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk_live_[0-9A-Za-z]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{20,}"),
)
BACKTICK_PATH_RE = re.compile(r"`((?:services|scripts|monitoring|frontends|libs|docs)/[A-Za-z0-9_./-]+)`")
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
EXPECTED_PREFIX = {
    "s1-incident-intake": ("S1_", "s1_"),
    "s9-ai-triage": ("S9_", "s9_"),
    "s6-emergency-integration": ("S6_", "s6_"),
    "s3-swarm-command": ("S3_", "s3_"),
    "s8-notifications": ("S8_", "s8_"),
    "s10-analytics": ("S10_", "s10_"),
    "s4s5-drone-stack": ("S45_", "s45_"),
}


@dataclass(frozen=True)
class Finding:
    severity: str
    category: str
    file: str
    line: int
    message: str
    note: str = ""


def _rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def _iter_files(include_frontend: bool, include_libs: bool) -> list[Path]:
    scopes: list[Path] = [ROOT / "services", ROOT / "scripts", ROOT / "monitoring"]
    if include_frontend:
        scopes.append(ROOT / "frontends")
    if include_libs:
        scopes.append(ROOT / "libs")

    files: list[Path] = []
    for p in ROOT.iterdir():
        if p.is_file() and not p.is_symlink() and p.name.endswith(tuple(SCAN_EXTS)):
            files.append(p)
        elif p.name in {".gitignore", ".env.example"} and p.is_file():
            files.append(p)

    for scope in scopes:
        if not scope.exists():
            continue
        for item in scope.rglob("*"):
            if item.is_symlink() or not item.is_file():
                continue
            if any(part in IGNORE_DIRS for part in item.parts):
                continue
            if item.name.endswith(IGNORE_SUFFIXES):
                continue
            if item.suffix in SCAN_EXTS or item.name in {".env.example", "Dockerfile"}:
                files.append(item)
    return sorted(set(files))


def _audit_empty_files(files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for f in files:
        if f.stat().st_size == 0:
            rel = _rel(f)
            if f.name == "__init__.py":
                out.append(Finding("info", "empty_file", rel, 0, "Empty __init__.py package marker"))
            elif f.suffix == ".md":
                out.append(Finding("medium", "empty_file", rel, 0, "Empty markdown file"))
            elif f.name == ".env.example":
                out.append(Finding("low", "empty_file", rel, 0, "Empty .env.example"))
            else:
                out.append(Finding("high", "empty_file", rel, 0, "Empty source/config file"))
    return out


def _audit_todos(files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for f in files:
        if f.suffix not in {".py", ".js", ".ts", ".html", ".yml", ".yaml", ".md"}:
            continue
        if f.name == "audit_repo.py":
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), 1):
            m = TODO_RE.search(line)
            if m:
                snippet = line.strip()[:50]
                out.append(Finding("medium", "todo", _rel(f), idx, f"{m.group(1)}: {snippet}"))
    return out


def _is_stub_body(body: list[ast.stmt]) -> str | None:
    stmts = list(body)
    if stmts and isinstance(stmts[0], ast.Expr) and isinstance(stmts[0].value, ast.Constant) and isinstance(stmts[0].value.value, str):
        stmts = stmts[1:]
    if len(stmts) != 1:
        return None
    s = stmts[0]
    if isinstance(s, ast.Pass):
        return "pass"
    if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is Ellipsis:
        return "ellipsis"
    if isinstance(s, ast.Return) and (s.value is None or (isinstance(s.value, ast.Constant) and s.value.value is None)):
        return "return None"
    if isinstance(s, ast.Raise) and s.exc is not None:
        if (isinstance(s.exc, ast.Name) and s.exc.id == "NotImplementedError") or (
            isinstance(s.exc, ast.Call) and isinstance(s.exc.func, ast.Name) and s.exc.func.id == "NotImplementedError"
        ):
            return "NotImplementedError"
    return None


def _audit_stubs(files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for f in files:
        if f.suffix != ".py" or f.name == "__init__.py" or "tests" in f.parts:
            continue
        rel = _rel(f)
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = _is_stub_body(node.body)
                if kind is None:
                    continue
                if rel in INTENTIONAL_STUBS:
                    out.append(Finding("info", "stub", rel, node.lineno, f"{node.name} ({kind})", "intentional per documented spec"))
                elif f.name == "ml_stub.py":
                    out.append(Finding("medium", "stub", rel, node.lineno, f"{node.name} ({kind})", "legacy ml_stub.py"))
                elif kind == "ellipsis":
                    out.append(Finding("info", "stub", rel, node.lineno, f"{node.name} ({kind})", "Protocol/typing stub"))
                else:
                    out.append(Finding("high", "stub", rel, node.lineno, f"{node.name} ({kind})"))
    return out


def _audit_missing_per_service() -> tuple[list[Finding], list[dict[str, str]]]:
    findings: list[Finding] = []
    matrix: list[dict[str, str]] = []
    services_dir = ROOT / "services"
    if not services_dir.exists():
        return findings, matrix
    for svc in sorted(d for d in services_dir.iterdir() if d.is_dir() and d.name != "_legacy"):
        rel = _rel(svc)
        has_readme = (svc / "README.md").is_file()
        has_env = (svc / ".env.example").is_file()
        has_build = (svc / "pyproject.toml").is_file() or (svc / "requirements.txt").is_file()
        has_docker = (svc / "Dockerfile").is_file()
        test_files = list((svc / "tests").glob("test_*.py")) if (svc / "tests").is_dir() else []

        if not has_readme:
            findings.append(Finding("critical", "missing_file", f"{rel}/README.md", 0, "Missing service README.md"))
        if not has_env:
            findings.append(Finding("high", "missing_file", f"{rel}/.env.example", 0, "Missing .env.example"))
        if not has_build:
            findings.append(Finding("critical", "missing_file", rel, 0, "Missing pyproject.toml and requirements.txt"))
        if not has_docker:
            findings.append(Finding("high", "missing_file", f"{rel}/Dockerfile", 0, "Missing Dockerfile"))
        if (svc / "app" / "models.py").is_file() and not ((svc / "alembic.ini").is_file() and (svc / "alembic" / "env.py").is_file()):
            findings.append(Finding("medium", "missing_file", rel, 0, "Missing alembic.ini or alembic/env.py"))
        if len(test_files) < 3:
            findings.append(Finding("high", "missing_file", f"{rel}/tests", 0, f"Only {len(test_files)} test_*.py file(s)"))

        app_dir = svc / "app"
        if app_dir.is_dir():
            for pkg in sorted(p for p in app_dir.iterdir() if p.is_dir() and p.name != "__pycache__"):
                if not (pkg / "__init__.py").is_file():
                    findings.append(Finding("medium", "missing_file", _rel(pkg), 0, "Missing __init__.py"))

        matrix.append(
            {
                "service": svc.name,
                "readme": "OK" if has_readme else "MISSING",
                "env": "OK" if has_env else "MISSING",
                "docker": "OK" if has_docker else "MISSING",
                "tests": f"{len(test_files)} files",
            }
        )
    return findings, matrix


def _audit_unused_imports() -> list[Finding]:
    ruff = shutil.which("ruff") or str(ROOT / "services" / "s1-incident-intake" / ".venv" / "Scripts" / "ruff.exe")
    if not Path(ruff).exists() and not shutil.which("ruff"):
        return [Finding("info", "unused_import", "services", 0, "ruff unavailable; skipped F401 scan")]
    proc = subprocess.run(
        [ruff, "check", "--select", "F401", str(ROOT / "services")],
        capture_output=True,
        text=True,
    )
    out: list[Finding] = []
    for line in proc.stdout.splitlines():
        if "F401" in line:
            out.append(Finding("low", "unused_import", "services", 0, line.strip()[:120]))
    return out


def _audit_naming() -> list[Finding]:
    out: list[Finding] = []
    services_dir = ROOT / "services"
    for svc_name, (env_pfx, metric_pfx) in EXPECTED_PREFIX.items():
        cfg = services_dir / svc_name / "app" / "config.py"
        if cfg.is_file():
            txt = cfg.read_text(encoding="utf-8", errors="ignore")
            if env_pfx not in txt:
                out.append(Finding("low", "naming", _rel(cfg), 0, f"Expected env prefix {env_pfx}"))
        met = services_dir / svc_name / "app" / "metrics.py"
        if met.is_file():
            txt = met.read_text(encoding="utf-8", errors="ignore")
            if metric_pfx not in txt:
                out.append(Finding("low", "naming", _rel(met), 0, f"Expected metric prefix {metric_pfx}"))
    return out


def _audit_stale_docs(files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for f in files:
        if f.suffix != ".md" or f.name == "AUDIT.md":
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), 1):
            for ref in BACKTICK_PATH_RE.findall(line):
                if "*" in ref or "<" in ref:
                    continue
                if not (ROOT / ref).exists():
                    out.append(Finding("medium", "stale_doc", _rel(f), idx, f"Missing referenced path: {ref}"))
    return out


def _audit_test_coverage() -> tuple[list[Finding], list[dict[str, str]]]:
    findings: list[Finding] = []
    rows: list[dict[str, str]] = []
    services_dir = ROOT / "services"
    for svc in sorted(d for d in services_dir.iterdir() if d.is_dir() and d.name != "_legacy"):
        tests_dir = svc / "tests"
        existing = {p.name for p in tests_dir.glob("test_*.py")} if tests_dir.is_dir() else set()
        app_dir = svc / "app"
        if not app_dir.is_dir():
            continue
        for mod in sorted(app_dir.glob("*.py")):
            if mod.name in {"__init__.py", "__main__.py", "config.py", "db.py", "logging_config.py", "models.py", "schemas.py", "main.py"}:
                continue
            expected = f"test_{mod.stem}.py"
            if expected not in existing:
                findings.append(Finding("low", "test_gap", _rel(mod), 0, f"No {expected} found"))
                rows.append({"service": svc.name, "module": mod.name, "expected": expected, "status": "missing"})
            else:
                rows.append({"service": svc.name, "module": mod.name, "expected": expected, "status": "present"})
    return findings, rows


def _audit_git_status() -> tuple[list[Finding], str]:
    proc = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True)
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    mod = sum(1 for ln in lines if not ln.startswith("??"))
    unt = sum(1 for ln in lines if ln.startswith("??"))
    summary = "clean" if not lines else f"{mod} modified, {unt} untracked"
    findings: list[Finding] = []
    if lines:
        findings.append(
            Finding(
                "high",
                "git_status",
                ".",
                0,
                f"Working tree not clean ({summary})",
                "Phases 18-24 changes intentionally uncommitted until Phase 25",
            )
        )
    return findings, summary


def _audit_secrets(files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True)
    for rel in tracked.stdout.splitlines():
        if rel.endswith(".env") and not rel.endswith(".env.example"):
            out.append(Finding("critical", "secrets", rel, 0, "Committed .env file detected"))

    for f in files:
        if not (f.name.endswith(".env.example") or f.suffix in {".yml", ".yaml"}):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            for pat in BAD_SECRET_PATTERNS:
                if pat.search(line):
                    out.append(Finding("critical", "secrets", _rel(f), idx, f"Potential secret pattern {pat.pattern}"))
            m = SECRET_LINE_RE.search(line)
            if m:
                val = m.group(2)
                if val.startswith("${") or val.startswith("<") or val in KNOWN_DEV_VALUES:
                    continue
                if len(val) >= 20 and not val.startswith("http"):
                    out.append(Finding("critical", "secrets", _rel(f), idx, f"Non-default secret value for {m.group(1)}"))
    return out


def _audit_root() -> list[Finding]:
    out: list[Finding] = []
    if not (ROOT / "README.md").is_file():
        out.append(Finding("critical", "root", "README.md", 0, "Missing root README.md"))
    gi = ROOT / ".gitignore"
    if not gi.is_file():
        out.append(Finding("high", "root", ".gitignore", 0, "Missing root .gitignore"))
    else:
        txt = gi.read_text(encoding="utf-8", errors="ignore")
        active = [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        for pat in ("__pycache__", "*.pyc", ".venv", ".env", "node_modules", ".pytest_cache"):
            if not any(pat in ln for ln in active):
                out.append(Finding("high", "root", ".gitignore", 0, f"Pattern '{pat}' missing or commented out in .gitignore"))
    if not (ROOT / "LICENSE").is_file():
        out.append(Finding("medium", "root", "LICENSE", 0, "Missing root LICENSE file"))
    return out


def _render_markdown(
    findings: list[Finding],
    matrix: list[dict[str, str]],
    cov_rows: list[dict[str, str]],
    wt_summary: str,
    file_count: int,
) -> str:
    counts = Counter(f.severity for f in findings)
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    now = datetime.now(UTC).isoformat()

    lines = [
        "# ResQAnBeeX Repository Audit",
        f"Generated: {now}",
        "Scope: services/, scripts/, monitoring/, root files",
        f"Commit: `{commit}`",
        f"Working tree: {wt_summary}",
        "",
        "## Executive Summary",
        "",
        "| Severity | Count |",
        "|----------|-------|",
        f"| Critical | {counts['critical']} |",
        f"| High | {counts['high']} |",
        f"| Medium | {counts['medium']} |",
        f"| Low | {counts['low']} |",
        f"| Info | {counts['info']} |",
        "",
    ]

    for sev, title in (
        ("critical", "Critical Findings"),
        ("high", "High Findings"),
        ("medium", "Medium Findings"),
        ("low", "Low Findings"),
        ("info", "Info Findings"),
    ):
        subset = [f for f in findings if f.severity == sev]
        lines.append(f"## {title}")
        lines.append("")
        if not subset:
            lines.append("None.")
        else:
            for i, f in enumerate(subset[:50], 1):
                note_s = f" ({f.note})" if f.note else ""
                lines.append(f"- **[{sev.upper()}-{i}]** `{f.file}:{f.line}` ({f.category}): {f.message}{note_s}")
        lines.append("")

    lines.extend(["## Section: Empty Files", "", "| File | Note |", "|------|------|"])
    for f in findings:
        if f.category == "empty_file":
            lines.append(f"| `{f.file}` | {f.message} |")
    lines.extend(["", "## Section: TODO Markers", "", "| File | Line | Text |", "|------|------|------|"])
    for f in findings:
        if f.category == "todo":
            lines.append(f"| `{f.file}` | {f.line} | {f.message} |")
    lines.extend(["", "## Section: Missing Files Per Service", "", "| Service | README | .env.example | Dockerfile | tests/ |", "|---------|--------|--------------|------------|--------|"])
    for row in matrix:
        lines.append(f"| `{row['service']}` | {row['readme']} | {row['env']} | {row['docker']} | {row['tests']} |")
    lines.extend(["", "## Section: Test Coverage Gaps", "", "| Service | Module | Expected Test | Status |", "|---------|--------|---------------|--------|"])
    for row in cov_rows:
        if row["status"] == "missing":
            lines.append(f"| `{row['service']}` | `{row['module']}` | `{row['expected']}` | {row['status']} |")
    lines.extend(["", "## Section: Secrets Scan", ""])
    sec = [f for f in findings if f.category == "secrets"]
    if not sec:
        lines.append("No real secrets detected (known dev defaults excluded).")
    else:
        for f in sec:
            lines.append(f"- `{f.file}:{f.line}`: {f.message}")
    lines.extend(
        [
            "",
            "## Recommendations for Phase 25",
            "",
            "1. Resolve any CRITICAL findings (secrets / committed `.env` files) before pushing.",
            "2. Restore active `.gitignore` patterns (`__pycache__`, `*.pyc`, `.venv`, `.env`, `node_modules`, `.pytest_cache`) so caches stop showing in `git diff`.",
            "3. Commit all verified Phases 18-24 changes cleanly per service/feature.",
            "4. Address missing service READMEs/Dockerfiles/test gaps flagged as HIGH/MEDIUM where practical.",
            "",
            "## Methodology",
            f"- Scanned {file_count} files across repo scopes (excluding {', '.join(sorted(IGNORE_DIRS))}).",
            "- Tool: `scripts/audit_repo.py` (Phase 24, report-only).",
            "",
        ]
    )
    return "\n".join(lines)


@click.command()
@click.option("--output", default="docs/AUDIT.md", show_default=True)
@click.option("--include-frontend/--no-include-frontend", default=False)
@click.option("--include-libs/--no-include-libs", default=False)
@click.option("--verbose", is_flag=True)
@click.option("--strict", is_flag=True, help="Exit 1 if any critical findings exist")
def main(output: str, include_frontend: bool, include_libs: bool, verbose: bool, strict: bool) -> None:
    files = _iter_files(include_frontend=include_frontend, include_libs=include_libs)
    findings: list[Finding] = []
    findings += _audit_empty_files(files)
    findings += _audit_todos(files)
    findings += _audit_stubs(files)
    miss_findings, matrix = _audit_missing_per_service()
    findings += miss_findings
    findings += _audit_unused_imports()
    findings += _audit_naming()
    findings += _audit_stale_docs(files)
    cov_findings, cov_rows = _audit_test_coverage()
    findings += cov_findings
    git_findings, wt_summary = _audit_git_status()
    findings += git_findings
    findings += _audit_secrets(files)
    findings += _audit_root()

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.file, f.line))

    out_path = Path(output) if Path(output).is_absolute() else ROOT / output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_render_markdown(findings, matrix, cov_rows, wt_summary, len(files)), encoding="utf-8")

    counts = Counter(f.severity for f in findings)
    click.echo(
        f"Audit written to {output} | files={len(files)} | "
        f"critical={counts['critical']} high={counts['high']} medium={counts['medium']} "
        f"low={counts['low']} info={counts['info']}"
    )
    if verbose:
        for f in findings:
            click.echo(f"[{f.severity}] {f.file}:{f.line} {f.message}")
    if strict and counts["critical"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
