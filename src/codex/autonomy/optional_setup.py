"""Explicit, resource-bounded setup for optional Codespace capability lanes."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .control_plane import CREDENTIAL_ENV_NAMES
from .profile import CODESPACE_RESOURCE_POLICY, GIB, LiveCodespaceResourceProbe

UV_VERSION = "0.13.9"
NODE_MODULES_LIMIT_BYTES = int(1.25 * GIB)
PYTHON_HEAVY_LIMIT_BYTES = int(2.5 * GIB)
RUST_TARGET_LIMIT_BYTES = int(1.5 * GIB)
PLAYWRIGHT_LIMIT_BYTES = 1 * GIB


class OptionalSetupError(RuntimeError):
    """An optional capability lane could not be installed safely."""


def _safe_environment() -> dict[str, str]:
    environment = dict(os.environ)
    for name in CREDENTIAL_ENV_NAMES:
        environment.pop(name, None)
    environment.update(
        {
            "UV_CONCURRENT_BUILDS": "1",
            "UV_CONCURRENT_DOWNLOADS": "1",
            "UV_THREADPOOL_SIZE": "1",
            "CARGO_BUILD_JOBS": "1",
            "RAYON_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
            "NODE_OPTIONS": "--max-old-space-size=512",
            "PIP_NO_INPUT": "1",
        }
    )
    return environment


def _directory_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for candidate in path.rglob("*"):
        try:
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            continue
    return total


def _check_headroom(repo_root: Path) -> float:
    capacity = LiveCodespaceResourceProbe(repo_root).probe()
    free = capacity.disk_free_bytes
    if free is None:
        raise OptionalSetupError("measured free disk is unavailable; refusing heavy setup")
    if free < CODESPACE_RESOURCE_POLICY.minimum_disk_free_bytes:
        raise OptionalSetupError(
            f"measured free disk is {free / GIB:.1f} GiB; heavy setup requires at least 8 GiB"
        )
    return free / GIB


def _enforce_directory_limit(path: Path, maximum: int, label: str) -> None:
    measured = _directory_bytes(path)
    if measured > maximum:
        raise OptionalSetupError(
            f"{label} uses {measured / GIB:.2f} GiB and exceeds the {maximum / GIB:.2f} GiB cap"
        )


def _run(command: list[str], *, cwd: Path, timeout: int = 1200) -> None:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            check=False,
            env=_safe_environment(),
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OptionalSetupError(f"optional lane command failed: {type(exc).__name__}") from exc
    if result.returncode != 0:
        raise OptionalSetupError(f"optional lane command exited {result.returncode}")


def _venv_python(repo_root: Path) -> Path:
    python = repo_root / ".venv" / "bin" / "python"
    if not python.is_file():
        raise OptionalSetupError("the one-time .venv is missing; run update-content first")
    return python


def _sync_extra(repo_root: Path, extra: str) -> None:
    python = _venv_python(repo_root)
    _enforce_directory_limit(repo_root / ".venv", PYTHON_HEAVY_LIMIT_BYTES, "Python environment")
    _run(
        [str(python), "-m", "pip", "install", f"uv=={UV_VERSION}", "--quiet"],
        cwd=repo_root,
    )
    environment = _safe_environment()
    environment["UV_PROJECT_ENVIRONMENT"] = str(repo_root / ".venv")
    try:
        result = subprocess.run(
            [
                str(python),
                "-m",
                "uv",
                "sync",
                "--frozen",
                "--extra",
                "codespace",
                "--extra",
                extra,
                "--python",
                str(python),
            ],
            cwd=repo_root,
            check=False,
            env=environment,
            timeout=1200,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OptionalSetupError(f"locked Python lane setup failed: {type(exc).__name__}") from exc
    if result.returncode != 0:
        raise OptionalSetupError(f"locked Python lane setup exited {result.returncode}")
    _enforce_directory_limit(repo_root / ".venv", PYTHON_HEAVY_LIMIT_BYTES, "Python environment")


def _resolve_node(repo_root: Path) -> tuple[Path, Path, Path]:
    if shutil.which("npm") and shutil.which("node"):
        node = Path(shutil.which("node") or "")
        npm = Path(shutil.which("npm") or "")
        npx = Path(shutil.which("npx") or "")
        return node, npm, npx
    installer = repo_root / "scripts" / "autonomous" / "install_node_user.sh"
    if not installer.is_file():
        raise OptionalSetupError("Node 22 compatibility installer is unavailable")
    _run(["/bin/bash", str(installer)], cwd=repo_root)
    local_bin = Path.home() / ".local" / "bin"
    node, npm, npx = (local_bin / "node", local_bin / "npm", local_bin / "npx")
    if not all(path.is_file() for path in (node, npm, npx)):
        raise OptionalSetupError("explicit UI setup could not install a supported Node runtime")
    return node, npm, npx


def _setup_ui(repo_root: Path) -> dict[str, Any]:
    app_root = repo_root / "cognitive_app"
    _enforce_directory_limit(
        app_root / "node_modules", NODE_MODULES_LIMIT_BYTES, "cognitive_app node_modules"
    )
    _sync_extra(repo_root, "ui")
    _node, npm, _npx = _resolve_node(repo_root)
    _run([str(npm), "ci", "--prefer-offline", "--no-audit"], cwd=app_root)
    _enforce_directory_limit(
        app_root / "node_modules", NODE_MODULES_LIMIT_BYTES, "cognitive_app node_modules"
    )
    return {"node": str(_node), "frontend_root": str(app_root)}


def _setup_rust(repo_root: Path) -> dict[str, Any]:
    _enforce_directory_limit(repo_root / "target", RUST_TARGET_LIMIT_BYTES, "Rust target")
    cargo = shutil.which("cargo")
    if not cargo:
        raise OptionalSetupError("cargo is unavailable; enable the optional Rust lane first")
    _run([cargo, "check", "--locked"], cwd=repo_root)
    _enforce_directory_limit(repo_root / "target", RUST_TARGET_LIMIT_BYTES, "Rust target")
    return {"cargo": cargo, "mode": "check-only"}


def _setup_browser(repo_root: Path) -> dict[str, Any]:
    browser_root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache" / "ms-playwright"))
    _enforce_directory_limit(browser_root, PLAYWRIGHT_LIMIT_BYTES, "Playwright browsers")
    _sync_extra(repo_root, "browser")
    python = _venv_python(repo_root)
    environment = _safe_environment()
    environment["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_root)
    result = subprocess.run(
        [str(python), "-m", "playwright", "install", "chromium"],
        cwd=repo_root,
        check=False,
        env=environment,
        timeout=1200,
    )
    if result.returncode != 0:
        raise OptionalSetupError(f"Playwright Chromium setup exited {result.returncode}")
    _enforce_directory_limit(browser_root, PLAYWRIGHT_LIMIT_BYTES, "Playwright browsers")
    return {"browser_root": str(browser_root), "install": "chromium"}


def setup_lane(repo_root: str | Path, lane: str) -> dict[str, Any]:
    root = Path(repo_root).resolve()
    free_gib = _check_headroom(root)
    if lane == "ui":
        details = _setup_ui(root)
    elif lane == "rust":
        details = _setup_rust(root)
    elif lane == "embedding":
        _sync_extra(root, "embedding")
        details = {}
    elif lane == "training":
        _sync_extra(root, "training")
        details = {}
    elif lane == "browser":
        details = _setup_browser(root)
    else:
        raise OptionalSetupError(f"unknown optional lane: {lane}")
    return {
        "ok": True,
        "lane": lane,
        "disk_free_gib": round(free_gib, 2),
        "default_installed": False,
        **details,
    }
