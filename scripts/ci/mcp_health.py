#!/usr/bin/env python3
"""Sanitized health probe for the local Cognitive Brain/MCP surface."""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
import urllib.parse
from typing import Any


def approved_api_base(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.username or parsed.password or parsed.fragment or parsed.query or parsed.path not in {"", "/"}:
        raise ValueError("MCP API origin is invalid")
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")
    raise ValueError("MCP API origin is not approved")


def probe(base: str) -> dict[str, Any]:
    result: dict[str, Any] = {"base": base, "server_observed": False, "capabilities": None, "fallback": "REST/CLI"}
    try:
        approved_api_base(base)
        req = urllib.request.Request(f"{base}/api/capabilities", headers={"Accept": "application/json"}, method="GET")
        with urllib.request.urlopen(req, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        result.update({"server_observed": True, "capabilities": payload})
    except ValueError as exc:
        result.update({"error": f"configuration: {exc}", "exit_code": 3})
    except urllib.error.HTTPError as exc:
        result.update({"error": f"HTTP {exc.code}", "exit_code": 3})
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        result.update({"error": f"transport: {type(exc).__name__}", "exit_code": 3})
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=os.environ.get("CODEX_CLI_API_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = probe(args.base)
    except Exception as exc:
        report = {"base": args.base, "server_observed": False, "error": f"{type(exc).__name__}", "exit_code": 3}
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(report.get("exit_code", 0))


if __name__ == "__main__":
    raise SystemExit(main())
