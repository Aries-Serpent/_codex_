"""Redacted capability and credential probe for the maintainer control plane."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.autonomous.launch_playwright_mcp import (  # noqa: E402
    build_environment,
    resolve_chromium,
)

DEFAULT_CLI_API_URL = "http://127.0.0.1:8765"


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalized_probe_error(error_type: str) -> dict[str, Any]:
    return {
        "attempted": True,
        "error_type": error_type,
        "message": error_type,
    }


def report_probe(probe: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return probe()
    except Exception:
        return normalized_probe_error("probe_exception")


def command_available(name: str) -> bool:
    return shutil.which(name) is not None


def environment_presence(names: tuple[str, ...]) -> dict[str, bool]:
    return {name: bool(os.environ.get(name)) for name in names}


def sanitize_remote(value: str) -> str:
    """Return a log-safe remote containing no URL credentials or query."""
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme and parsed.hostname:
        host = parsed.hostname
        if ":" in host:
            host = f"[{host}]"
        try:
            port = parsed.port
        except ValueError:
            port = None
        if port:
            host = f"{host}:{port}"
        return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))
    if "@" in value and ":" in value:
        _, host_path = value.rsplit("@", 1)
        return host_path.split("?", 1)[0]
    return value.split("?", 1)[0]


def approved_api_origin(value: str) -> bool:
    """Allow loopback by default and explicitly approved HTTPS origins."""
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if (
        parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        return False
    if parsed.hostname.lower() in {"localhost", "127.0.0.1", "::1"}:
        return True
    configured = os.environ.get("CODEX_ALLOWED_CLI_API_ORIGINS", "")
    approved = {origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()}
    return parsed.scheme == "https" and value.rstrip("/") in approved


def git_state() -> dict[str, Any]:
    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", "--no-pager", *args],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    status = git("status", "--porcelain=v1")
    return {
        "branch": git("branch", "--show-current") or None,
        "head": git("rev-parse", "HEAD"),
        "dirty": bool(status),
        "remote_origin": sanitize_remote(git("remote", "get-url", "origin")) or None,
    }


def github_identity_probe() -> dict[str, Any]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        return {"attempted": False, "credential_present": False, "http_status": None}

    request = urllib.request.Request(
        "https://api.github.com/user",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return {
                "attempted": True,
                "credential_present": True,
                "credential_source": (
                    "GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") else "GH_TOKEN"
                ),
                "http_status": response.status,
                "authenticated_actor": payload.get("login"),
            }
    except urllib.error.HTTPError as exc:
        return {
            "attempted": True,
            "credential_present": True,
            "credential_source": "GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") else "GH_TOKEN",
            "http_status": exc.code,
            "error_type": "http_error",
            "message": "http_error",
        }
    except urllib.error.URLError as exc:
        error_type = "dns_error" if isinstance(exc.reason, socket.gaierror) else "url_error"
        return normalized_probe_error(error_type) | {
            "credential_present": True,
            "credential_source": "GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") else "GH_TOKEN",
            "http_status": None,
        }
    except socket.gaierror:
        return normalized_probe_error("dns_error") | {
            "credential_present": True,
            "http_status": None,
        }
    except TimeoutError:
        return normalized_probe_error("timeout") | {
            "credential_present": True,
            "http_status": None,
        }
    except (json.JSONDecodeError, UnicodeDecodeError):
        return normalized_probe_error("malformed_json") | {
            "credential_present": True,
            "http_status": None,
        }
    except OSError:
        return normalized_probe_error("os_error") | {
            "credential_present": True,
            "http_status": None,
        }


def gh_probe() -> dict[str, Any]:
    if not command_available("gh"):
        return {"installed": False, "authenticated": None}

    result = subprocess.run(
        ["gh", "auth", "status"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return {
        "installed": True,
        "authenticated": result.returncode == 0,
        "exit_code": result.returncode,
    }


def copilot_cli_probe() -> dict[str, Any]:
    executable = shutil.which("copilot")
    if not executable:
        return {
            "installed": False,
            "authenticated": None,
            "help_available": False,
            "version": None,
        }

    try:
        version_result = subprocess.run(
            [executable, "--version"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        help_result = subprocess.run(
            [executable, "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        return {
            "installed": True,
            "authenticated": None,
            "help_available": False,
            "version": None,
            "error_type": "timeout",
        }
    except OSError:
        return {
            "installed": True,
            "authenticated": None,
            "help_available": False,
            "version": None,
            "error_type": "os_error",
        }

    version_lines = version_result.stdout.strip().splitlines()
    version = version_lines[0][:120] if version_result.returncode == 0 and version_lines else None
    return {
        "installed": True,
        "authenticated": None,
        "help_available": help_result.returncode == 0,
        "version": version,
        "version_exit_code": version_result.returncode,
        "help_exit_code": help_result.returncode,
    }


def public_repo_probe() -> dict[str, Any]:
    request = urllib.request.Request(
        "https://api.github.com/repos/Aries-Serpent/_codex_",
        headers={"Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return {
                "http_status": response.status,
                "description": payload.get("description"),
                "default_branch": payload.get("default_branch"),
                "archived": payload.get("archived"),
            }
    except urllib.error.HTTPError as exc:
        return {
            "http_status": exc.code,
            "error_type": "http_error",
            "message": "http_error",
        }
    except urllib.error.URLError as exc:
        error_type = "dns_error" if isinstance(exc.reason, socket.gaierror) else "url_error"
        return normalized_probe_error(error_type) | {"http_status": None}
    except socket.gaierror:
        return normalized_probe_error("dns_error") | {"http_status": None}
    except TimeoutError:
        return normalized_probe_error("timeout") | {"http_status": None}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return normalized_probe_error("malformed_json") | {"http_status": None}
    except OSError:
        return normalized_probe_error("os_error") | {"http_status": None}


def cli_api_probe() -> dict[str, Any]:
    base_url = (
        os.environ.get("CODEX_CLI_API_URL")
        or os.environ.get("COPILOT_CLI_BASE_URL")
        or DEFAULT_CLI_API_URL
    ).rstrip("/")
    report_base_url = sanitize_remote(base_url)
    if not approved_api_origin(base_url):
        return {
            "reachable": False,
            "http_status": None,
            "base_url": report_base_url,
            "blocked_reason": "origin_not_approved",
        }
    try:
        with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as response:
            return {
                "reachable": True,
                "http_status": response.status,
                "base_url": report_base_url,
            }
    except urllib.error.HTTPError as exc:
        return {
            "reachable": False,
            "http_status": exc.code,
            "base_url": report_base_url,
            "error_type": "http_error",
            "message": "http_error",
        }
    except urllib.error.URLError as exc:
        error_type = "dns_error" if isinstance(exc.reason, socket.gaierror) else "url_error"
        return normalized_probe_error(error_type) | {
            "reachable": False,
            "http_status": None,
            "base_url": report_base_url,
        }
    except socket.gaierror:
        return normalized_probe_error("dns_error") | {
            "reachable": False,
            "http_status": None,
            "base_url": report_base_url,
        }
    except TimeoutError:
        return normalized_probe_error("timeout") | {
            "reachable": False,
            "http_status": None,
            "base_url": report_base_url,
        }
    except OSError:
        return normalized_probe_error("os_error") | {
            "reachable": False,
            "http_status": None,
            "base_url": report_base_url,
        }


def mcp_probe() -> dict[str, Any]:
    validator = ROOT / "scripts" / "validate_mcp.py"
    workspace_config = ROOT / ".vscode" / "mcp.json"
    root_config = ROOT / ".mcp.json"
    repository_config = ROOT / ".github" / "mcp.json"
    if not validator.exists():
        return {"documented": False, "probe_available": False}
    return {
        "documented": True,
        "probe_available": True,
        "workspace_configured": workspace_config.exists(),
        "root_configured": root_config.exists(),
        "repository_configured": repository_config.exists(),
        "host_exposed": False,
        "exposure_status": "configured_but_not_verified_in_current_copilot_host",
    }


def playwright_launch_probe(executable: Path | None) -> dict[str, Any]:
    if executable is None:
        return {
            "browser": "chromium",
            "executable_exists": False,
            "usable": False,
            "exit_code": None,
            "error_type": "executable_missing",
        }

    try:
        result = subprocess.run(
            [str(executable), "--version"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            env=build_environment(),
        )
    except subprocess.TimeoutExpired:
        return {
            "browser": "chromium",
            "executable_exists": True,
            "usable": False,
            "exit_code": None,
            "error_type": "timeout",
        }
    except OSError:
        return {
            "browser": "chromium",
            "executable_exists": True,
            "usable": False,
            "exit_code": None,
            "error_type": "os_error",
        }

    return {
        "browser": "chromium",
        "executable_exists": True,
        "usable": result.returncode == 0,
        "exit_code": result.returncode,
        "error_type": None if result.returncode == 0 else "incompatible_or_missing_runtime",
    }


def playwright_probe() -> dict[str, Any]:
    package_dir = ROOT / "cognitive_app" / "node_modules" / "@playwright" / "test"
    cli_dir = ROOT / "cognitive_app" / "node_modules" / "playwright"
    package_available = package_dir.is_dir()
    cli_available = cli_dir.is_dir()

    cache_roots = {
        (
            Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
            if os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
            else Path.home() / ".cache" / "ms-playwright"
        ),
        ROOT / "cognitive_app" / "node_modules" / ".cache" / "ms-playwright",
    }
    browser_names = set()
    executable_candidates: list[Path] = []
    native_browser = Path("/home/vscode/.local/portable-root/usr/lib/chromium/chrome")
    portable_browser = Path("/home/vscode/.local/portable-root/usr/bin/chromium")
    if native_browser.is_file():
        executable_candidates.append(native_browser)
        browser_names.add("chromium")
    if portable_browser.is_file():
        executable_candidates.append(portable_browser)
        browser_names.add("chromium")

    resolved_launcher_browser = resolve_chromium()
    if resolved_launcher_browser is not None:
        executable_candidates.insert(0, resolved_launcher_browser)
        browser_names.add("chromium")

    for cache_root in cache_roots:
        if not cache_root.is_dir():
            continue
        for child in cache_root.iterdir():
            if not child.is_dir():
                continue
            name = child.name.lower()
            if name.startswith("chromium"):
                browser_names.add("chromium")
            elif name.startswith("firefox"):
                browser_names.add("firefox")
            elif name.startswith("webkit"):
                browser_names.add("webkit")

        executable_candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux64/chrome")))
        executable_candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux/chrome")))
        executable_candidates.extend(
            sorted(
                cache_root.glob(
                    "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"
                )
            )
        )

    browsers = sorted(browser_names)
    executable = executable_candidates[0] if executable_candidates else None
    launch = playwright_launch_probe(executable)
    if launch["usable"]:
        status = "ready"
    elif browsers:
        status = "browser_incompatible"
    elif package_available or cli_available:
        status = "package_only"
    else:
        status = "not_installed"
    return {
        "status": status,
        "package_available": package_available,
        "cli_available": cli_available,
        "browsers": browsers,
        "launch_probe": launch,
    }


def vscode_extension_probe() -> dict[str, bool]:
    code = shutil.which("code")
    if not code:
        return {"code_cli_available": False}

    result = subprocess.run(
        [code, "--list-extensions"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    installed = set(result.stdout.splitlines()) if result.returncode == 0 else set()
    relevant = (
        "github.copilot",
        "github.copilot-chat",
        "github.vscode-pull-request-github",
        "github.vscode-github-actions",
        "ms-python.python",
        "ms-python.debugpy",
        "ms-playwright.playwright",
    )
    return {"code_cli_available": True, **{name: name in installed for name in relevant}}


def main() -> int:
    tool_names = (
        "git",
        "code",
        "gh",
        "copilot",
        "curl",
        "node",
        "npm",
        "npx",
        "python3",
        "python3.12",
        "go",
        "cargo",
        "docker",
        "podman",
        "actionlint",
    )
    credential_names = (
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "CODEX_MASTER_KEY",
        "CODEX_BACKUP_KEY",
        "CODEX_ADMIN_KEY",
        "AGENT_GITHUB_TOKEN",
    )

    report = {
        "timestamp": utc_timestamp(),
        "python": list(sys.version_info[:3]),
        "workspace": str(ROOT),
        "codespace": {
            "detected": bool(os.environ.get("CODESPACE_NAME")),
            "name": os.environ.get("CODESPACE_NAME"),
            "workspace_from_environment": os.environ.get("CODESPACE_VSCODE_FOLDER"),
            "name_is_runtime_evidence_only": True,
        },
        "git": report_probe(git_state),
        "tools": {name: command_available(name) for name in tool_names},
        "credentials": environment_presence(credential_names),
        "github_identity": report_probe(github_identity_probe),
        "gh": report_probe(gh_probe),
        "copilot_cli": report_probe(copilot_cli_probe),
        "playwright": report_probe(playwright_probe),
        "public_repository": report_probe(public_repo_probe),
        "cli_api": report_probe(cli_api_probe),
        "mcp": report_probe(mcp_probe),
        "vscode": report_probe(vscode_extension_probe),
        "workspace_files": {
            "venv": (ROOT / ".venv" / "bin" / "python").is_file(),
            "node_modules": (ROOT / "cognitive_app" / "node_modules").is_dir(),
            "playwright_package": (
                ROOT / "cognitive_app" / "node_modules" / "@playwright" / "test"
            ).is_dir(),
        },
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
