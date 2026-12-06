"""Packaged sanitized MCP/Cognitive Brain health probe."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import urllib.parse


def probe(base: str) -> dict:
    parsed = urllib.parse.urlsplit(base)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        return {"server_observed": False, "error": "configuration: MCP API origin is invalid", "exit_code": 3}
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return {"server_observed": False, "error": "configuration: MCP API origin is not approved", "exit_code": 3}
    try:
        port = parsed.port or 80
    except ValueError:
        return {"server_observed": False, "error": "configuration: MCP API port is invalid", "exit_code": 3}
    host = parsed.hostname
    normalized = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")
    try:
        connection = http.client.HTTPConnection(host, port=port, timeout=5)
        connection.request("GET", "/api/capabilities", headers={"Accept": "application/json"})
        response = connection.getresponse()
        data = response.read()
        if response.status >= 400:
            return {"base": normalized, "server_observed": False, "error": f"HTTP {response.status}", "exit_code": 3}
        payload = json.loads(data.decode("utf-8"))
        return {"base": normalized, "server_observed": True, "capabilities": payload, "fallback": "REST/CLI"}
    except (http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"base": normalized, "server_observed": False, "error": f"transport: {type(exc).__name__}", "exit_code": 3}
    finally:
        if "connection" in locals():
            connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codex-maintainer-mcp-health", description="Local Cognitive Brain/MCP health")
    parser.add_argument("--base", default=os.environ.get("CODEX_CLI_API_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = probe(args.base)
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(report.get("exit_code", 0))


if __name__ == "__main__":
    raise SystemExit(main())
