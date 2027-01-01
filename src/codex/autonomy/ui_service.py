"""Explicit loopback-only lifecycle for the optional Codespace UI services."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import shutil
import signal
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any

from .control_plane import CREDENTIAL_ENV_NAMES

API_PORT = 8765
UI_PORT = 5173
BIND_HOST = "127.0.0.1"
API_MARKER = "cognitive_app.src.server.cli_api_server:app"
UI_MARKER = "npm run dev"


class UIServiceError(RuntimeError):
    """The optional UI service lifecycle could not complete safely."""


def runtime_dir() -> Path:
    configured = os.environ.get("CODEX_RUNTIME_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".codex" / "runtime"


def _safe_environment() -> dict[str, str]:
    environment = dict(os.environ)
    for name in CREDENTIAL_ENV_NAMES:
        environment.pop(name, None)
    environment.update(
        {
            "COGNITIVE_APP_HOST": BIND_HOST,
            "COGNITIVE_APP_PORT": str(UI_PORT),
            "NODE_OPTIONS": "--max-old-space-size=512",
            "UV_CONCURRENT_BUILDS": "1",
            "UV_CONCURRENT_DOWNLOADS": "1",
        }
    )
    return environment


def _process_cwd(pid: int) -> Path | None:
    try:
        return Path(os.readlink(f"/proc/{pid}/cwd")).resolve()
    except OSError:
        return None


def _process_command(pid: int) -> str:
    try:
        return (
            Path(f"/proc/{pid}/cmdline")
            .read_bytes()
            .replace(b"\0", b" ")
            .decode("utf-8", errors="replace")
        )
    except OSError:
        return ""


def _owned(pid: int, cwd: Path, marker: str) -> bool:
    process_cwd = _process_cwd(pid)
    expected = cwd.resolve()
    return process_cwd == expected and marker in _process_command(pid)


def _metadata_path(name: str) -> Path:
    return runtime_dir() / f"{name}.owner.json"


def _read_metadata(name: str) -> dict[str, Any] | None:
    path = _metadata_path(name)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _write_metadata(name: str, payload: dict[str, Any]) -> None:
    directory = runtime_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = _metadata_path(name)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    os.replace(temporary, path)


def _probe(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "http" or parsed.username or parsed.password:
            return False
        host = parsed.hostname
        if host is None or not ipaddress.ip_address(host).is_loopback:
            return False
        port = parsed.port or 80
        if not 1 <= port <= 65535:
            return False
    except (ValueError, OSError):
        return False

    connection: http.client.HTTPConnection | None = None
    try:
        connection = http.client.HTTPConnection(host, port=port, timeout=2)
        connection.request("GET", parsed.path or "/", headers={"Connection": "close"})
        response = connection.getresponse()
        return 200 <= response.status < 500
    except (http.client.HTTPException, TimeoutError, OSError):
        return False
    finally:
        if connection is not None:
            connection.close()


def _start_process(
    *,
    name: str,
    command: list[str],
    cwd: Path,
    marker: str,
) -> subprocess.Popen[bytes]:
    directory = runtime_dir()
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / f"{name}.log"
    with log_path.open("ab") as log:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=_safe_environment(),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    _write_metadata(
        name,
        {
            "pid": process.pid,
            "cwd": str(cwd.resolve()),
            "marker": marker,
            "bind_host": BIND_HOST,
            "log": str(log_path),
        },
    )
    return process


def _wait_until_ready(process: subprocess.Popen[bytes], url: str) -> bool:
    for _ in range(15):
        if process.poll() is not None:
            return False
        if _probe(url):
            return True
        time.sleep(1)
    return False


def service_status(name: str, expected_cwd: Path | None = None) -> dict[str, Any]:
    metadata = _read_metadata(name)
    if metadata is None:
        return {"running": False, "reason": "owner_metadata_missing"}
    pid = metadata.get("pid")
    cwd = metadata.get("cwd")
    marker = metadata.get("marker")
    expected_marker = API_MARKER if name == "cli_api_server" else UI_MARKER
    if not isinstance(pid, int) or not isinstance(cwd, str) or marker != expected_marker:
        return {"running": False, "reason": "owner_metadata_invalid"}
    if expected_cwd is not None and Path(cwd).resolve() != expected_cwd.resolve():
        return {"running": False, "reason": "owner_cwd_mismatch"}
    return {
        "running": _owned(pid, Path(cwd), marker),
        "pid": pid,
        "cwd": cwd,
        "bind_host": metadata.get("bind_host"),
    }


def stop_service(name: str, expected_cwd: Path | None = None) -> dict[str, Any]:
    metadata = _read_metadata(name)
    metadata_path = _metadata_path(name)
    if metadata is None:
        metadata_path.unlink(missing_ok=True)
        return {"stopped": False, "reason": "not_owned"}
    pid = metadata.get("pid")
    cwd = metadata.get("cwd")
    marker = metadata.get("marker")
    expected_marker = API_MARKER if name == "cli_api_server" else UI_MARKER
    if not isinstance(pid, int) or not isinstance(cwd, str) or marker != expected_marker:
        metadata_path.unlink(missing_ok=True)
        return {"stopped": False, "reason": "invalid_owner_metadata"}
    cwd_path = Path(cwd)
    if expected_cwd is not None and cwd_path.resolve() != expected_cwd.resolve():
        metadata_path.unlink(missing_ok=True)
        return {"stopped": False, "reason": "owner_cwd_mismatch"}
    if not _owned(pid, cwd_path, marker):
        metadata_path.unlink(missing_ok=True)
        return {"stopped": False, "reason": "not_owned"}
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        if not _owned(pid, cwd_path, marker):
            metadata_path.unlink(missing_ok=True)
            return {"stopped": True, "pid": pid}
        time.sleep(0.1)
    if _owned(pid, cwd_path, marker):
        os.kill(pid, signal.SIGKILL)
    metadata_path.unlink(missing_ok=True)
    return {"stopped": True, "pid": pid, "forced": True}


def start_ui_services(repo_root: str | Path) -> dict[str, Any]:
    root = Path(repo_root).resolve()
    python = root / ".venv" / "bin" / "python"
    npm = shutil.which("npm")
    if not python.is_file() or not npm:
        raise UIServiceError("run `codex setup ui` before starting the optional UI lane")
    current = ui_services_status(root)
    if current["api"]["running"] and current["ui"]["running"]:
        return {"started": False, "already_running": True, **current}
    api: subprocess.Popen[bytes] | None = None
    frontend: subprocess.Popen[bytes] | None = None
    try:
        if not current["api"]["running"]:
            api = _start_process(
                name="cli_api_server",
                command=[
                    str(python),
                    "-m",
                    "uvicorn",
                    API_MARKER,
                    "--host",
                    BIND_HOST,
                    "--port",
                    str(API_PORT),
                    "--workers",
                    "1",
                    "--log-level",
                    "warning",
                ],
                cwd=root,
                marker=API_MARKER,
            )
            if not _wait_until_ready(api, f"http://{BIND_HOST}:{API_PORT}/api/health"):
                raise UIServiceError("CLI API service failed loopback health verification")
        if not current["ui"]["running"]:
            frontend = _start_process(
                name="cognitive_app",
                command=[
                    npm,
                    "run",
                    "dev",
                    "--",
                    "--host",
                    BIND_HOST,
                    "--port",
                    str(UI_PORT),
                ],
                cwd=root / "cognitive_app",
                marker=UI_MARKER,
            )
            if not _wait_until_ready(frontend, f"http://{BIND_HOST}:{UI_PORT}/"):
                raise UIServiceError("Cognitive App failed loopback health verification")
    except Exception:
        if frontend is not None:
            stop_service("cognitive_app")
        if api is not None:
            stop_service("cli_api_server")
        raise
    return {"started": True, "bind_host": BIND_HOST, **ui_services_status(root)}


def stop_ui_services(repo_root: str | Path) -> dict[str, Any]:
    root = Path(repo_root).resolve()
    return {
        "ui": stop_service("cognitive_app", root / "cognitive_app"),
        "api": stop_service("cli_api_server", root),
        "bind_host": BIND_HOST,
    }


def ui_services_status(repo_root: str | Path) -> dict[str, Any]:
    root = Path(repo_root).resolve()
    return {
        "api": service_status("cli_api_server", root),
        "ui": service_status("cognitive_app", root / "cognitive_app"),
        "bind_host": BIND_HOST,
    }
