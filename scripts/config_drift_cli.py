"""CLI for inspecting S3<->S6 static fleet capacity config drift.

Usage:
    python scripts/config_drift_cli.py check [--trigger] [--json]
    python scripts/config_drift_cli.py show-s3-config [--json]
    python scripts/config_drift_cli.py show-s6-inventory [--json]
    python scripts/config_drift_cli.py diff [--json]

Exit codes: 0=no drift / ok, 1=drift detected, 2=API error, 3=unreachable.
"""

import json
import os
import sys
from typing import Any

import click
import httpx

S3_URL = os.getenv("S3_BASE_URL", "http://localhost:18003").rstrip("/")
S6_URL = os.getenv("S6_BASE_URL", "http://localhost:18006").rstrip("/")
S6_API_KEY = os.getenv("S6_API_KEY", "dev-key-change-me")


def _req(method: str, url: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        r = httpx.request(method, url, headers=headers or {}, timeout=15.0)
    except httpx.RequestError as exc:
        click.echo(f"Unreachable: {url} ({exc})", err=True)
        sys.exit(3)
    if r.status_code >= 400:
        click.echo(f"API error {r.status_code} from {url}: {r.text}", err=True)
        sys.exit(2)
    return r.json()


def _compare(s3_cfg: dict[str, Any], s6_bases: dict[str, Any]) -> list[dict[str, Any]]:
    s3_q: dict[tuple[str, str, str], int] = {}
    for b in s3_cfg.get("bases", []):
        for ut, subs in b.get("fleet", {}).items():
            for sub, qty in subs.items():
                s3_q[(b["base_id"], ut, sub)] = int(qty)

    s6_q: dict[tuple[str, str, str], int] = {}
    for b in s6_bases.get("items", []):
        for ut, subs in b.get("resources", {}).items():
            for sub, counts in subs.items():
                s6_q[(b["id"], ut, sub)] = int(counts["quantity"])

    items = []
    for k in sorted(set(s3_q) | set(s6_q)):
        v3, v6 = s3_q.get(k), s6_q.get(k)
        if v3 == v6:
            continue
        dtype = (
            "missing_in_s3"
            if v3 is None
            else ("missing_in_s6" if v6 is None else "quantity_mismatch")
        )
        items.append(
            {
                "base_id": k[0],
                "unit_type": k[1],
                "unit_subtype": k[2],
                "s3_quantity": v3,
                "s6_quantity": v6,
                "drift_type": dtype,
            }
        )
    return items


@click.group()
def cli() -> None:
    """Inspect S3 vs S6 static fleet configuration drift."""


@cli.command("check")
@click.option("--trigger", is_flag=True, default=False)
@click.option("--json", "as_json", is_flag=True, default=False)
def check_cmd(trigger: bool, as_json: bool) -> None:
    if trigger:
        data = _req(
            "POST",
            f"{S6_URL}/api/v1/admin/config-drift/check",
            headers={"X-API-Key": S6_API_KEY},
        )
    else:
        data = _req("GET", f"{S6_URL}/api/v1/admin/config-drift")
    if as_json:
        click.echo(json.dumps(data, indent=2))
    else:
        click.echo(
            f"drifted={data['drifted']} result={data.get('last_check_result')} "
            f"items={len(data.get('items', []))}"
        )
        for item in data.get("items", []):
            click.echo(
                f"  [{item['drift_type']}] {item['base_id']} "
                f"{item['unit_type']}:{item['unit_subtype']} "
                f"s3={item['s3_quantity']} s6={item['s6_quantity']}"
            )
    sys.exit(1 if data.get("drifted") else 0)


@cli.command("show-s3-config")
@click.option("--json", "as_json", is_flag=True, default=False)
def show_s3_cmd(as_json: bool) -> None:
    data = _req("GET", f"{S3_URL}/api/v1/admin/config")
    click.echo(json.dumps(data, indent=2) if as_json or True else "")


@cli.command("show-s6-inventory")
@click.option("--json", "as_json", is_flag=True, default=False)
def show_s6_cmd(as_json: bool) -> None:
    data = _req("GET", f"{S6_URL}/api/v1/bases")
    click.echo(json.dumps(data, indent=2) if as_json or True else "")


@cli.command("diff")
@click.option("--json", "as_json", is_flag=True, default=False)
def diff_cmd(as_json: bool) -> None:
    s3_cfg = _req("GET", f"{S3_URL}/api/v1/admin/config")
    s6_bases = _req("GET", f"{S6_URL}/api/v1/bases")
    items = _compare(s3_cfg, s6_bases)
    if as_json:
        click.echo(json.dumps({"drifted": bool(items), "items": items}, indent=2))
    elif not items:
        click.echo("No config drift detected between S3 and S6.")
    else:
        for item in items:
            click.echo(
                f"  [{item['drift_type']}] {item['base_id']} "
                f"{item['unit_type']}:{item['unit_subtype']} "
                f"s3={item['s3_quantity']} s6={item['s6_quantity']}"
            )
    sys.exit(1 if items else 0)


if __name__ == "__main__":
    cli()
