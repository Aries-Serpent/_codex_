#!/usr/bin/env python3
"""Launch-time Codespace runtime and MCP availability setup."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.autonomous.copilot_cloud_route import mutation_authority_error  # noqa: E402
from scripts.ci._token_resolver import (  # noqa: E402
    resolve_credential,
    run_gh,
)

DESIRED_IDLE_TIMEOUT_MINUTES = 240
DESIRED_RETENTION_PERIOD_MINUTES = 43200
DESIRED_KEEPALIVE_SECONDS = 15 * 60
REQUIRED_MCP_SERVERS = ("github", "codex-cognitive-brain", "playwright")
APPROVED_GITHUB_MCP_URL = "https://api.githubcopilot.com/mcp/"


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_http_url(value: str) -> bool:
    return value == APPROVED_GITHUB_MCP_URL


def _command_available(value: str) -> bool:
    expanded = value.replace("${workspaceFolder}", str(ROOT))
    if "${" in expanded:
        return False
    path = Path(expanded).expanduser()
    if path.is_absolute() or "/" in expanded:
        return path.is_file() and os.access(path, os.X_OK)
    return shutil.which(expanded) is not None


def mcp_config_report() -> dict[str, Any]:
    path = ROOT / ".vscode" / "mcp.json"
    if not path.is_file():
        return {"ok": False, "path": str(path), "missing": True}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "path": str(path), "error": type(exc).__name__}
    if not isinstance(payload, dict):
        return {"ok": False, "path": str(path), "error": "root_not_object"}
    servers = payload.get("servers")
    if not isinstance(servers, dict):
        return {"ok": False, "path": str(path), "error": "servers_not_object"}
    missing = [name for name in REQUIRED_MCP_SERVERS if name not in servers]
    misconfigured: list[str] = []
    for name in REQUIRED_MCP_SERVERS:
        if name in missing:
            continue
        server = servers[name]
        if not isinstance(server, dict):
            if name != "github":
                misconfigured.append(f"{name}_not_object")
            continue
        expected_type = "http" if name == "github" else "stdio"
        if server.get("type") != expected_type:
            misconfigured.append(f"{name}_type")
        transport_field = "url" if name == "github" else "command"
        transport = server.get(transport_field)
        if not isinstance(transport, str) or not transport.strip():
            misconfigured.append(f"{name}_{transport_field}")
        elif name == "github" and not _valid_http_url(transport):
            misconfigured.append("github_url")
        elif name != "github":
            args = server.get("args")
            if (
                not isinstance(args, list)
                or not args
                or not all(isinstance(argument, str) and argument.strip() for argument in args)
            ):
                misconfigured.append(f"{name}_args")
            if not _command_available(transport):
                misconfigured.append(f"{name}_command")
    github = servers.get("github")
    if "github" in servers:
        if not isinstance(github, dict):
            misconfigured.append("github_not_object")
        else:
            headers = github.get("headers")
            authorization = headers.get("Authorization") if isinstance(headers, dict) else None
            if authorization != "Bearer ${env:CODEX_GITHUB_MCP_TOKEN}":
                misconfigured.append("github_authorization")
    return {
        "ok": not missing and not misconfigured,
        "path": str(path),
        "configured": sorted(servers),
        "missing": missing,
        "misconfigured": misconfigured,
    }


def probe_http_endpoint(url: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return {"ok": True, "http_status": response.status}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http_status": exc.code, "error_type": "http_error"}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"ok": False, "http_status": None, "error_type": "transport"}


def cognitive_brain_mcp_processes() -> list[dict[str, Any]]:
    processes: list[dict[str, Any]] = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            raw = (
                (proc / "cmdline")
                .read_bytes()
                .replace(b"\0", b" ")
                .decode("utf-8", errors="replace")
            )
            cwd = Path((proc / "cwd").resolve())
        except (OSError, RuntimeError):
            continue
        if "scripts/autonomous/mcp_server.py" not in raw:
            continue
        if cwd != ROOT and ROOT not in cwd.parents:
            continue
        processes.append({"pid": int(proc.name), "cwd": str(cwd)})
    return sorted(processes, key=lambda item: item["pid"])


def local_services_report() -> dict[str, Any]:
    cli_api = probe_http_endpoint("http://127.0.0.1:8765/api/health")
    cognitive_app = probe_http_endpoint("http://127.0.0.1:5173/")
    mcp_processes = cognitive_brain_mcp_processes()
    keepalive = keepalive_report()
    return {
        "ok": bool(cli_api["ok"] and cognitive_app["ok"] and keepalive["ok"] and mcp_processes),
        "cli_api": cli_api,
        "cognitive_app": cognitive_app,
        "cognitive_brain_mcp": {"ok": bool(mcp_processes), "processes": mcp_processes},
        "keepalive": keepalive,
    }


def ensure_session_report() -> dict[str, Any]:
    runtime_dir = Path(
        os.environ.get("CODEX_RUNTIME_DIR", str(Path.home() / ".codex" / "runtime"))
    ).expanduser()
    services = local_services_report()
    resume_result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "autonomous" / "codespace_session_guard.py"),
            "resume",
            "--runtime-dir",
            str(runtime_dir),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    try:
        resume = json.loads(resume_result.stdout)
    except json.JSONDecodeError:
        resume = {"resumed": False, "mode": "resume_command", "reason": "invalid_json"}
    return {
        "ok": bool(resume.get("resumed") or resume.get("mode") == "cold_bootstrap"),
        "launched_post_start": False,
        "post_start_exit_code": None,
        "initial": services,
        "final": services,
        "optional_services_required": False,
        "resume": resume,
    }


def decode_mcp_json(body: bytes) -> dict[str, Any]:
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    try:
        payload = json.loads(text)
        return payload if isinstance(payload, dict) else {}
    except json.JSONDecodeError:
        pass
    for line in text.splitlines():
        if line.startswith("data:"):
            data = line.removeprefix("data:").strip()
            if not data:
                continue
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                return payload
    return {}


def github_mcp_report() -> dict[str, Any]:
    from scripts.ci._token_resolver import CredentialResolution

    try:
        credential = resolve_credential(
            "read",
            repository="Aries-Serpent/_codex_",
            preferred_source="GITHUB_TOKEN",
        )
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}

    if not isinstance(credential, CredentialResolution):
        return {"ok": False, "error": "credential_resolution_invalid"}

    headers = {
        "Authorization": f"Bearer {credential.token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "codespace-runtime-setup", "version": "1.0"},
        },
    }
    request = urllib.request.Request(
        "https://api.githubcopilot.com/mcp/",
        data=json.dumps(initialize).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            status = response.status
            initialize_payload = decode_mcp_json(response.read())
            session_id = response.headers.get("MCP-Session-Id")
    except Exception as exc:
        return {"ok": False, "source": credential.source, "error": type(exc).__name__}

    if status != 200 or not isinstance(initialize_payload, dict):
        return {"ok": False, "source": credential.source, "http_status": status}

    negotiated_result = initialize_payload.get("result")
    negotiated_version = (
        negotiated_result.get("protocolVersion") if isinstance(negotiated_result, dict) else None
    )
    if not isinstance(negotiated_version, str) or not negotiated_version.strip():
        negotiated_version = "2025-03-26"

    tool_headers = dict(headers)
    tool_headers["MCP-Protocol-Version"] = negotiated_version
    if session_id:
        tool_headers["MCP-Session-Id"] = session_id
    tools_request = urllib.request.Request(
        "https://api.githubcopilot.com/mcp/",
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {
                    "_meta": {
                        "io.modelcontextprotocol/protocolVersion": negotiated_version,
                    }
                },
            }
        ).encode("utf-8"),
        headers=tool_headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(tools_request, timeout=15) as response:
            tools_status = response.status
            tools_payload = decode_mcp_json(response.read())
    except Exception as exc:
        return {
            "ok": False,
            "source": credential.source,
            "initialize_http_status": status,
            "error": type(exc).__name__,
        }

    tools = (
        tools_payload.get("result", {}).get("tools", []) if isinstance(tools_payload, dict) else []
    )
    names = sorted(str(tool.get("name")) for tool in tools if isinstance(tool, dict))
    return {
        "ok": tools_status == 200 and bool(names),
        "source": credential.source,
        "initialize_http_status": status,
        "tools_http_status": tools_status,
        "tool_count": len(names),
        "tools": names,
    }


def apply_platform_limits() -> dict[str, Any]:
    authority_error = mutation_authority_error(operation="admin_write")
    if authority_error:
        return {
            "ok": False,
            "applied": False,
            "reason": authority_error,
        }

    name = os.environ.get("CODESPACE_NAME", "").strip()
    if not name:
        return {"ok": False, "applied": False, "reason": "CODESPACE_NAME_unavailable"}

    try:
        credential = resolve_credential(
            "admin_write",
            repository="Aries-Serpent/_codex_",
        )
    except Exception as exc:
        return {"ok": False, "applied": False, "reason": type(exc).__name__}

    result = run_gh(
        [
            "api",
            "--method",
            "PATCH",
            f"/user/codespaces/{name}",
            "-F",
            f"idle_timeout_minutes={DESIRED_IDLE_TIMEOUT_MINUTES}",
            "-F",
            f"retention_period_minutes={DESIRED_RETENTION_PERIOD_MINUTES}",
            "--jq",
            "{idle_timeout_minutes: .idle_timeout_minutes, retention_period_minutes: .retention_period_minutes, state: .state}",
        ],
        credential=credential,
        repository="Aries-Serpent/_codex_",
        operation="admin_write",
    )
    if result.returncode != 0:
        return {
            "ok": False,
            "applied": False,
            "source": credential.source,
            "exit_code": result.returncode,
        }

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        payload = {}
    idle = payload.get("idle_timeout_minutes")
    retention = payload.get("retention_period_minutes")
    idle_applied = type(idle) is int and idle == DESIRED_IDLE_TIMEOUT_MINUTES
    retention_applied = type(retention) is int and retention == DESIRED_RETENTION_PERIOD_MINUTES
    return {
        "ok": True,
        "applied": idle_applied and retention_applied,
        "source": credential.source,
        "requested_idle_timeout_minutes": DESIRED_IDLE_TIMEOUT_MINUTES,
        "observed_idle_timeout_minutes": idle,
        "requested_retention_period_minutes": DESIRED_RETENTION_PERIOD_MINUTES,
        "observed_retention_period_minutes": retention,
        "platform_policy_limit": not idle_applied or not retention_applied,
    }


def playwright_report() -> dict[str, Any]:
    try:
        from scripts.autonomous.launch_playwright_mcp import resolve_chromium, resolve_npx

        npx = resolve_npx()
        chromium = resolve_chromium()
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
    return {
        "ok": npx is not None and chromium is not None,
        "npx": str(npx) if npx is not None else None,
        "chromium": str(chromium) if chromium is not None else None,
    }


def keepalive_report() -> dict[str, Any]:
    active_window = int(
        os.environ.get("CODEX_KEEPALIVE_ACTIVE_WINDOW_SECONDS", str(DESIRED_KEEPALIVE_SECONDS))
    )
    max_duration = int(
        os.environ.get("CODEX_KEEPALIVE_MAX_DURATION_SECONDS", str(DESIRED_KEEPALIVE_SECONDS))
    )
    runtime_dir = Path(os.environ.get("CODEX_RUNTIME_DIR", str(Path.home() / ".codex" / "runtime")))
    try:
        from scripts.autonomous.codespace_keepalive import read_status

        status = read_status(runtime_dir)
    except Exception:
        status = {"running": False, "active": False}
    live_running = bool(status.get("running"))
    live_active = bool(status.get("active"))
    live_max_duration = status.get("max_duration_seconds")
    live_max_ok = type(live_max_duration) is int and live_max_duration >= DESIRED_KEEPALIVE_SECONDS
    return {
        "ok": (
            active_window >= DESIRED_KEEPALIVE_SECONDS
            and max_duration >= DESIRED_KEEPALIVE_SECONDS
            and live_running
            and live_active
            and live_max_ok
        ),
        "configured_active_window_seconds": active_window,
        "configured_max_duration_seconds": max_duration,
        "status": {
            "running": bool(status.get("running", True)) if status else False,
            "active": bool(status.get("active", False)),
            "remaining_seconds": status.get("remaining_seconds"),
            "max_duration_seconds": status.get("max_duration_seconds"),
        },
    }


def current_branch() -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "branch", "--show-current"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return os.environ.get("GITHUB_HEAD_REF") or "detached"
    branch = result.stdout.strip() if result.returncode == 0 else ""
    return branch or os.environ.get("GITHUB_HEAD_REF") or "detached"


def safety_doctor_report() -> dict[str, Any]:
    source_root = ROOT / "src"
    if str(source_root) not in sys.path:
        sys.path.insert(0, str(source_root))
    from codex.autonomy.doctor import doctor_codespace

    payload = doctor_codespace(ROOT).as_dict()
    payload["report_type"] = "safety_doctor"
    payload["optional_services_required"] = False
    return payload


def build_report(apply_limits: bool) -> dict[str, Any]:
    return {
        "report_type": "optional_capability_report",
        "generated_at": utc_timestamp(),
        "repository": "Aries-Serpent/_codex_",
        "branch": current_branch(),
        "mcp_config": mcp_config_report(),
        "github_mcp": github_mcp_report(),
        "playwright": playwright_report(),
        "keepalive": keepalive_report(),
        "local_services": local_services_report(),
        "safety_doctor": safety_doctor_report(),
        "optional_services_required": False,
        "platform_limits": (
            apply_platform_limits()
            if apply_limits
            else {
                "ok": True,
                "applied": False,
                "reason": "not_requested",
            }
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply-platform-limits", action="store_true")
    parser.add_argument("--ensure-session", action="store_true")
    parser.add_argument(
        "--capabilities",
        action="store_true",
        help="Explicitly report optional cloud, MCP, UI, browser, and service capabilities",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.ensure_session:
        report = ensure_session_report()
        success = bool(report.get("ok"))
    elif args.capabilities or args.apply_platform_limits:
        report = build_report(args.apply_platform_limits)
        success = not args.apply_platform_limits or bool(report["platform_limits"].get("ok"))
    else:
        report = safety_doctor_report()
        report.setdefault("report_type", "safety_doctor")
        report.setdefault("optional_services_required", False)
        success = bool(report.get("passed"))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
