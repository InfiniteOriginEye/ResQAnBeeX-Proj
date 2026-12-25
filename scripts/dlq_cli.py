"""Unified DLQ administration CLI for ResQAnBeeX pipeline services (S1, S9, S6, S3).

Usage:
    python scripts/dlq_cli.py list --service all
    python scripts/dlq_cli.py inspect --service s1 --id <uuid> [--include-payload]
    python scripts/dlq_cli.py replay --service s1 --id <uuid>
    python scripts/dlq_cli.py delete --service s1 --id <uuid> --confirm
    python scripts/dlq_cli.py bulk-replay --service s3 --since <ISO> [--dry-run]
    python scripts/dlq_cli.py health --service all
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

import click
import httpx

DEFAULT_SERVICES: dict[str, dict[str, str]] = {
    "s1": {
        "base_url": os.getenv("S1_BASE_URL", "http://localhost:18001"),
        "api_key": os.getenv("S1_API_KEY", "dev-key-change-me"),
    },
    "s9": {
        "base_url": os.getenv("S9_BASE_URL", "http://localhost:18009"),
        "api_key": os.getenv("S9_API_KEY", "dev-key-change-me"),
    },
    "s6": {
        "base_url": os.getenv("S6_BASE_URL", "http://localhost:18006"),
        "api_key": os.getenv("S6_API_KEY", "dev-key-change-me"),
    },
    "s3": {
        "base_url": os.getenv("S3_BASE_URL", "http://localhost:18003"),
        "api_key": os.getenv("S3_API_KEY", "dev-key-change-me"),
    },
    "s8": {
        "base_url": os.getenv("S8_BASE_URL", "http://localhost:18008"),
        "api_key": os.getenv("S8_API_KEY", "dev-key-change-me"),
    },
}

SERVICE_CHOICES = list(DEFAULT_SERVICES.keys())


def _load_config(config_path: str | None) -> dict[str, dict[str, str]]:
    cfg = {k: dict(v) for k, v in DEFAULT_SERVICES.items()}
    if config_path:
        data = json.loads(Path(config_path).read_text(encoding="utf-8"))
        for svc, vals in data.items():
            if svc in cfg and isinstance(vals, dict):
                cfg[svc].update(vals)
    return cfg


def _request(
    method: str,
    url: str,
    *,
    api_key: str | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    headers = {"X-API-Key": api_key} if api_key else {}
    try:
        resp = httpx.request(
            method, url, headers=headers, params=params, json=json_body, timeout=15.0
        )
    except httpx.RequestError as exc:
        click.echo(f"Unreachable: {url} ({exc})", err=True)
        sys.exit(3)
    if resp.status_code >= 400:
        click.echo(f"API error {resp.status_code} from {url}: {resp.text}", err=True)
        sys.exit(1)
    return resp.json()


def _color(text: str, code: str, no_color: bool) -> str:
    if no_color or not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def _print_table(svc: str, items: list[dict[str, Any]], no_color: bool) -> None:
    header = _color(f"=== {svc.upper()} DLQ ({len(items)} entries) ===", "1;36", no_color)
    click.echo(header)
    if not items:
        click.echo("  (empty)")
        return
    for row in items:
        err = (row.get("last_error") or "")[:80]
        click.echo(
            f"  {row['id']}  type={row['dlq_type']}  attempts={row['attempts']}  "
            f"failed_at={row['failed_at']}  err={err}"
        )


@click.group()
@click.option("--config", "config_path", type=click.Path(exists=True), default=None)
@click.option("--no-color", is_flag=True, default=False)
@click.pass_context
def cli(ctx: click.Context, config_path: str | None, no_color: bool) -> None:
    ctx.ensure_object(dict)
    ctx.obj["services"] = _load_config(config_path)
    ctx.obj["no_color"] = no_color


@cli.command("list")
@click.option(
    "--service",
    "service_name",
    type=click.Choice(SERVICE_CHOICES + ["all"]),
    default="all",
)
@click.option("--dlq-type", type=click.Choice(["outbox", "consumer"]), default=None)
@click.option("--since", default=None)
@click.option("--until", default=None)
@click.option("--error-contains", default=None)
@click.option("--limit", type=int, default=50)
@click.option("--offset", type=int, default=0)
@click.option("--json", "as_json", is_flag=True, default=False)
@click.pass_context
def list_cmd(
    ctx: click.Context,
    service_name: str,
    dlq_type: str | None,
    since: str | None,
    until: str | None,
    error_contains: str | None,
    limit: int,
    offset: int,
    as_json: bool,
) -> None:
    targets = SERVICE_CHOICES if service_name == "all" else [service_name]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if dlq_type:
        params["dlq_type"] = dlq_type
    if since:
        params["since"] = since
    if until:
        params["until"] = until
    if error_contains:
        params["error_contains"] = error_contains

    combined: dict[str, Any] = {}
    for svc in targets:
        cfg = ctx.obj["services"][svc]
        url = f"{cfg['base_url'].rstrip('/')}/api/v1/admin/dlq"
        data = _request("GET", url, api_key=cfg["api_key"], params=params)
        combined[svc] = data
        if not as_json:
            _print_table(svc, data.get("items", []), ctx.obj["no_color"])
    if as_json:
        click.echo(json.dumps(combined if service_name == "all" else combined[service_name], indent=2))


@cli.command("inspect")
@click.option("--service", "service_name", type=click.Choice(SERVICE_CHOICES), required=True)
@click.option("--id", "entry_id", required=True)
@click.option("--include-payload", is_flag=True, default=False)
@click.pass_context
def inspect_cmd(
    ctx: click.Context, service_name: str, entry_id: str, include_payload: bool
) -> None:
    cfg = ctx.obj["services"][service_name]
    url = f"{cfg['base_url'].rstrip('/')}/api/v1/admin/dlq/{entry_id}"
    data = _request(
        "GET",
        url,
        api_key=cfg["api_key"],
        params={"include_payload": "true"} if include_payload else None,
    )
    click.echo(json.dumps(data, indent=2))


@cli.command("replay")
@click.option("--service", "service_name", type=click.Choice(SERVICE_CHOICES), required=True)
@click.option("--id", "entry_id", required=True)
@click.pass_context
def replay_cmd(ctx: click.Context, service_name: str, entry_id: str) -> None:
    cfg = ctx.obj["services"][service_name]
    url = f"{cfg['base_url'].rstrip('/')}/api/v1/admin/dlq/{entry_id}/replay"
    data = _request("POST", url, api_key=cfg["api_key"])
    click.echo(json.dumps(data, indent=2))


@cli.command("delete")
@click.option("--service", "service_name", type=click.Choice(SERVICE_CHOICES), required=True)
@click.option("--id", "entry_id", required=True)
@click.option("--confirm", is_flag=True, default=False)
@click.pass_context
def delete_cmd(ctx: click.Context, service_name: str, entry_id: str, confirm: bool) -> None:
    if not confirm:
        click.echo("Refusing to delete without --confirm", err=True)
        sys.exit(2)
    cfg = ctx.obj["services"][service_name]
    url = f"{cfg['base_url'].rstrip('/')}/api/v1/admin/dlq/{entry_id}"
    data = _request("DELETE", url, api_key=cfg["api_key"])
    click.echo(json.dumps(data, indent=2))


@cli.command("bulk-replay")
@click.option("--service", "service_name", type=click.Choice(SERVICE_CHOICES), required=True)
@click.option("--dlq-type", type=click.Choice(["outbox", "consumer"]), default=None)
@click.option("--since", default=None)
@click.option("--until", default=None)
@click.option("--error-contains", default=None)
@click.option("--max-entries", type=int, default=50)
@click.option("--dry-run", is_flag=True, default=False)
@click.pass_context
def bulk_replay_cmd(
    ctx: click.Context,
    service_name: str,
    dlq_type: str | None,
    since: str | None,
    until: str | None,
    error_contains: str | None,
    max_entries: int,
    dry_run: bool,
) -> None:
    cfg = ctx.obj["services"][service_name]
    if dry_run:
        params: dict[str, Any] = {"limit": max_entries, "offset": 0}
        if dlq_type:
            params["dlq_type"] = dlq_type
        if since:
            params["since"] = since
        if until:
            params["until"] = until
        if error_contains:
            params["error_contains"] = error_contains
        url = f"{cfg['base_url'].rstrip('/')}/api/v1/admin/dlq"
        data = _request("GET", url, api_key=cfg["api_key"], params=params)
        click.echo(f"[DRY RUN] {service_name}: {data.get('total', 0)} matching entries")
        _print_table(service_name, data.get("items", []), ctx.obj["no_color"])
        return

    body: dict[str, Any] = {"max_entries": max_entries}
    if dlq_type:
        body["dlq_type"] = dlq_type
    if since:
        body["since"] = since
    if until:
        body["until"] = until
    if error_contains:
        body["error_contains"] = error_contains
    url = f"{cfg['base_url'].rstrip('/')}/api/v1/admin/dlq/bulk-replay"
    data = _request("POST", url, api_key=cfg["api_key"], json_body=body)
    click.echo(json.dumps(data, indent=2))


@cli.command("health")
@click.option(
    "--service",
    "service_name",
    type=click.Choice(SERVICE_CHOICES + ["all"]),
    default="all",
)
@click.pass_context
def health_cmd(ctx: click.Context, service_name: str) -> None:
    targets = SERVICE_CHOICES if service_name == "all" else [service_name]
    for svc in targets:
        cfg = ctx.obj["services"][svc]
        url = f"{cfg['base_url'].rstrip('/')}/health"
        data = _request("GET", url)
        dlq = data.get("dlq", {})
        click.echo(
            f"{svc.upper():3s} status={data.get('status')} "
            f"dlq_total={dlq.get('total', 'n/a')} dlq_recent={dlq.get('recent', 'n/a')}"
        )


if __name__ == "__main__":
    cli()
