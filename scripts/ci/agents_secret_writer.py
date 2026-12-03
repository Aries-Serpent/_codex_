#!/usr/bin/env python3
"""Redacted REST writer for GitHub Copilot Agents secrets and variables."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ci._secrets_encryption_helper import encrypt_secret  # noqa: E402
from scripts.ci._token_resolver import (  # noqa: E402
    TokenResolutionError,
    resolve_credential,
)

API_ROOT = "https://api.github.com"
API_VERSION = "2026-03-10"
SECRET_ENV_PREFIX = "COPILOT_MCP_"
SECRET_LIKE_NAMES = ("TOKEN", "SECRET", "PRIVATE_KEY", "CLIENT_SECRET", "REFRESH", "PASSWORD")


def api_request(
    token: str, method: str, path: str, body: dict[str, Any] | None = None
) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        API_ROOT + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            payload = json.loads(raw.decode("utf-8")) if raw else {}
            return response.status, payload
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code, {"error_type": "http_error"}
    except (OSError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        return 0, {"error_type": "transport_error"}


def redact_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    redacted: dict[str, Any] = {}
    for key, value in payload.items():
        if key in {"encrypted_value", "value", "token", "key", "private_key", "secret"}:
            continue
        if isinstance(value, dict):
            redacted[key] = redact_payload(value)
        elif isinstance(value, list):
            redacted[key] = [
                redact_payload(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            redacted[key] = value
    return redacted


def split_repo(repository: str) -> tuple[str, str]:
    parts = repository.strip().split("/", 1)
    if len(parts) != 2 or not all(parts):
        raise ValueError("repository must use OWNER/REPO")
    return parts[0], parts[1]


def secret_name_is_safe(name: str) -> bool:
    if not name or name[0].isdigit():
        return False
    if name.startswith("GITHUB_"):
        return False
    return all(
        character.isascii() and (character.isalnum() or character == "_") for character in name
    )


def variable_value_is_secret(name: str, value: str) -> bool:
    upper_name = name.upper()
    if any(marker in upper_name for marker in SECRET_LIKE_NAMES):
        return True
    for marker in ("ghp_", "gho_", "ghu_", "ghs_", "github_pat_", "ghr_"):
        if marker in value.lower():
            return True
    if value.startswith("-----BEGIN"):
        return True
    return False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("repo", "org"), default="repo")
    parser.add_argument("--kind", choices=("secret", "variable"), required=True)
    parser.add_argument("--action", choices=("list", "get", "set", "delete"), required=True)
    parser.add_argument("--name", default="")
    parser.add_argument("--value", default="")
    parser.add_argument("--value-env", default="")
    parser.add_argument(
        "--repository", default=os.environ.get("GITHUB_REPOSITORY", "Aries-Serpent/_codex_")
    )
    parser.add_argument("--org", default="Aries-Serpent")
    parser.add_argument("--visibility", choices=("all", "private", "selected"), default="selected")
    parser.add_argument("--selected-repository-id", action="append", type=int, default=[])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def build_path(args: argparse.Namespace, suffix: str = "") -> str:
    owner, repo = split_repo(args.repository)
    if args.scope == "repo":
        return f"/repos/{owner}/{repo}/agents/{args.kind}s{suffix}"
    return f"/orgs/{args.org}/agents/{args.kind}s{suffix}"


def resolve_value(args: argparse.Namespace) -> str:
    if args.value_env:
        return os.environ.get(args.value_env, "")
    return args.value


def run(args: argparse.Namespace) -> dict[str, Any]:
    if args.kind == "secret" and args.value:
        raise ValueError("--value is not allowed for secret values; use --value-env")
    if args.kind == "secret" and args.action == "set" and not args.value_env:
        raise ValueError("--value-env is required for secret creation")
    if args.action in {"set", "get", "delete"} and not args.name:
        raise ValueError("--name is required")
    if not secret_name_is_safe(args.name) and args.name:
        raise ValueError("invalid secret or variable name")

    if args.dry_run:
        return {
            "dry_run": True,
            "scope": args.scope,
            "kind": args.kind,
            "action": args.action,
            "name": args.name or None,
        }

    value = resolve_value(args) if args.action == "set" else ""
    if args.action == "set" and args.kind == "secret" and not value:
        raise ValueError("--value-env environment variable is missing or empty")
    if args.action == "set" and args.kind == "variable":
        if not value:
            raise ValueError("--value or --value-env is required")
        if variable_value_is_secret(args.name, value):
            raise ValueError("secret-like variable value refused; use Agents secrets")

    resolution = resolve_credential("repo_variable_write", repository=args.repository)
    token = resolution.token

    encoded_name = urllib.request.pathname2url(args.name) if args.name else ""
    base_path = build_path(args)

    if args.action == "list":
        status, payload = api_request(token, "GET", base_path)
        if status != 200:
            return {"ok": False, "status": status, "kind": args.kind, "action": "list"}
        items = payload.get(f"{args.kind}s", []) if isinstance(payload, dict) else []
        visible_items = [redact_payload(item) for item in items if isinstance(item, dict)]
        return {"ok": True, "status": status, "kind": args.kind, "items": visible_items}

    name_path = f"{base_path}/{encoded_name}" if args.name else base_path

    if args.action == "get":
        status, payload = api_request(token, "GET", name_path)
        return {
            "ok": status == 200,
            "status": status,
            "kind": args.kind,
            "item": redact_payload(payload),
        }

    if args.action == "delete":
        status, _ = api_request(token, "DELETE", name_path)
        return {
            "ok": status in (204, 200),
            "status": status,
            "kind": args.kind,
            "action": "delete",
            "name": args.name,
        }

    if args.kind == "variable":
        body: dict[str, Any] = {"name": args.name, "value": value}
        if args.scope == "org":
            body["visibility"] = args.visibility
            if args.visibility == "selected":
                body["selected_repository_ids"] = args.selected_repository_id
        status, payload = api_request(
            token, "POST" if args.action == "set" else "GET", base_path, body
        )
        if args.scope == "repo" and status == 201:
            return {
                "ok": True,
                "status": status,
                "kind": "variable",
                "action": "set",
                "name": args.name,
            }
        if args.scope == "org" and status in (200, 201, 204):
            return {
                "ok": True,
                "status": status,
                "kind": "variable",
                "action": "set",
                "name": args.name,
            }
        # Existing variables use PATCH; set falls back to update safely.
        status, payload = api_request(token, "PATCH", name_path, body)
        return {
            "ok": status in (200, 204),
            "status": status,
            "kind": "variable",
            "action": "set",
            "name": args.name,
        }

    if not value:
        raise ValueError("--value-env is required for secret creation")

    public_key_path = f"{base_path}/public-key"
    public_status, public_key = api_request(token, "GET", public_key_path)
    if public_status != 200 or not isinstance(public_key, dict):
        return {
            "ok": False,
            "status": public_status,
            "kind": "secret",
            "action": "set",
            "error": "public-key-unavailable",
        }

    try:
        encrypted = encrypt_secret(value, public_key["key"], public_key["key_id"])
    except (OSError, RuntimeError, TypeError, ValueError, KeyError):
        return {
            "ok": False,
            "status": 0,
            "kind": "secret",
            "action": "set",
            "error": "encryption-failed",
        }

    body = {
        "encrypted_value": encrypted["encrypted_value"],
        "key_id": encrypted["key_id"],
    }
    if args.scope == "org":
        body["visibility"] = args.visibility
        if args.visibility == "selected":
            body["selected_repository_ids"] = args.selected_repository_id

    status, payload = api_request(token, "PUT", name_path, body)
    return {
        "ok": status in (201, 204),
        "status": status,
        "kind": "secret",
        "action": "set",
        "name": args.name,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = run(args)
    except (TokenResolutionError, ValueError) as exc:
        report = {"ok": False, "error": str(exc)}
        if args.json:
            print(json.dumps(report, sort_keys=True))
        else:
            print(json.dumps(report, sort_keys=True))
        return 1

    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(json.dumps(report, sort_keys=True))
    return 0 if report.get("ok", report.get("dry_run") is True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
