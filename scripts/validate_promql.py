"""Fallback YAML & basic PromQL syntax validator for monitoring/alerts.yml.

Used when `promtool` is unavailable in the environment.
"""

import re
import sys
from collections import Counter
from pathlib import Path

import yaml

VALID_SEVERITIES = {"critical", "warning", "info"}
DURATION_RE = re.compile(r"^\d+(ms|s|m|h|d|w|y)$")
TRAILING_OP_RE = re.compile(r"(==|!=|>=|<=|>|<|\+|-|\*|/|and|or|unless)\s*$", re.IGNORECASE)


def check_balanced(expr: str) -> str | None:
    pairs = {"(": ")", "{": "}", "[": "]"}
    stack: list[str] = []
    in_quote: str | None = None
    escaped = False
    for ch in expr:
        if escaped:
            escaped = False
            continue
        if in_quote:
            if ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in pairs.values():
            if not stack or stack.pop() != ch:
                return f"unbalanced bracket/paren near '{ch}'"
    if in_quote:
        return f"unclosed quote {in_quote}"
    if stack:
        return f"unclosed delimiters expecting {stack}"
    return None


def validate_file(path: Path) -> int:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        print("FAIL: root must contain a 'groups' list", file=sys.stderr)
        return 1

    seen_names: set[str] = set()
    sev_counts: Counter[str] = Counter()
    errors: list[str] = []
    total = 0

    for group in data["groups"]:
        gname = group.get("name", "<unnamed>")
        for rule in group.get("rules", []):
            total += 1
            alert = rule.get("alert")
            expr = str(rule.get("expr") or "").strip()
            for_dur = str(rule.get("for") or "").strip()
            labels = rule.get("labels") or {}
            annotations = rule.get("annotations") or {}

            if not alert:
                errors.append(f"[{gname}] missing 'alert' name")
                continue
            if alert in seen_names:
                errors.append(f"[{alert}] duplicate alert name")
            seen_names.add(alert)
            if not alert.startswith("ResQ"):
                errors.append(f"[{alert}] alert name must start with 'ResQ'")

            if not expr:
                errors.append(f"[{alert}] empty expr")
            else:
                bal_err = check_balanced(expr)
                if bal_err:
                    errors.append(f"[{alert}] {bal_err}")
                if TRAILING_OP_RE.search(expr):
                    errors.append(f"[{alert}] trailing operator in expr")

            if not DURATION_RE.match(for_dur):
                errors.append(f"[{alert}] invalid 'for' duration: {for_dur!r}")

            sev = str(labels.get("severity") or "")
            if sev not in VALID_SEVERITIES:
                errors.append(f"[{alert}] invalid severity: {sev!r}")
            else:
                sev_counts[sev] += 1

            if not annotations.get("summary"):
                errors.append(f"[{alert}] missing annotations.summary")
            if not annotations.get("description"):
                errors.append(f"[{alert}] missing annotations.description")

            print(f"PARSED [{sev:8s}] {alert} (for={for_dur})")

    print(
        f"SUMMARY: total_rules={total} unique={len(seen_names)} "
        f"critical={sev_counts['critical']} warning={sev_counts['warning']} info={sev_counts['info']}"
    )
    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1
    print("PASS: alerts.yml passed fallback YAML + PromQL sanity validation")
    return 0


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("monitoring/alerts.yml")
    sys.exit(validate_file(target))
