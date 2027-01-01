"""Measured cache quotas and protected cleanup planning for Codespaces."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from .profile import CODESPACE_RESOURCE_POLICY, GIB, MIB

MB = 1024**2


@dataclass(frozen=True, slots=True)
class CacheTarget:
    name: str
    paths: tuple[Path, ...]
    default_bytes: int
    heavy_bytes: int
    cleanup_safe: bool = False
    protected: bool = False
    artifact_suffixes: tuple[str, ...] = ()


def _path_bytes(path: Path, artifact_suffixes: tuple[str, ...] = ()) -> int:
    try:
        if path.is_file() or path.is_symlink():
            if artifact_suffixes and not path.name.lower().endswith(artifact_suffixes):
                return 0
            return path.stat().st_size
        if not path.is_dir():
            return 0
    except OSError:
        return 0
    total = 0
    for child in path.rglob("*"):
        try:
            if (child.is_file() or child.is_symlink()) and (
                not artifact_suffixes or child.name.lower().endswith(artifact_suffixes)
            ):
                total += child.stat().st_size
        except OSError:
            continue
    return total


def default_cache_targets(repo_root: str | Path) -> tuple[CacheTarget, ...]:
    root = Path(repo_root).resolve()
    home = Path.home()
    runtime = Path(os.environ.get("CODEX_RUNTIME_DIR", home / ".codex" / "runtime"))
    return (
        CacheTarget("pip-cache", (home / ".cache" / "pip",), int(1.5 * GIB), 3 * GIB, True),
        CacheTarget("uv-cache", (home / ".cache" / "uv",), int(1.5 * GIB), 3 * GIB, True),
        CacheTarget("python-environments", (root / ".venv",), int(1.5 * GIB), int(2.5 * GIB)),
        CacheTarget("pre-commit", (home / ".cache" / "pre-commit",), 512 * MIB, 512 * MIB, True),
        CacheTarget("npm-registry", (home / ".npm",), 512 * MIB, 512 * MIB, True),
        CacheTarget("ui-node-modules", (root / "cognitive_app" / "node_modules",), 0, int(1.25 * GIB), True),
        CacheTarget("playwright-browsers", (home / ".cache" / "ms-playwright",), 0, 1 * GIB, True),
        CacheTarget("cargo-registry", (home / ".cargo" / "registry",), 0, 750 * MIB, True),
        CacheTarget("rust-target", (root / "target",), 0, int(1.5 * GIB), True),
        CacheTarget(
            "test-output",
            (root / ".pytest_cache", root / ".mypy_cache", root / ".ruff_cache"),
            500 * MIB,
            1 * GIB,
            True,
        ),
        CacheTarget("codex-runtime", (runtime,), 250 * MIB, 500 * MIB),
        CacheTarget(
            "models",
            (root / "models",),
            0,
            0,
            False,
            True,
            (".gguf", ".bin", ".pt", ".pth", ".safetensors", ".onnx"),
        ),
        CacheTarget(
            "embeddings",
            (root / "embeddings",),
            0,
            750 * MIB,
            False,
            True,
            (".index", ".npy", ".faiss", ".bin"),
        ),
    )


def build_cache_report(
    repo_root: str | Path,
    *,
    targets: Iterable[CacheTarget] | None = None,
    heavy: bool = False,
    disk_free_bytes: int | None = None,
    disk_total_bytes: int | None = None,
) -> dict[str, object]:
    root = Path(repo_root).resolve()
    if disk_free_bytes is None or disk_total_bytes is None:
        usage = shutil.disk_usage(root)
        disk_free_bytes = int(usage.free) if disk_free_bytes is None else disk_free_bytes
        disk_total_bytes = int(usage.total) if disk_total_bytes is None else disk_total_bytes
    selected_targets = tuple(targets or default_cache_targets(root))
    rows: list[dict[str, object]] = []
    for target in selected_targets:
        measured = sum(_path_bytes(path, target.artifact_suffixes) for path in target.paths)
        quota = target.heavy_bytes if heavy else target.default_bytes
        rows.append(
            {
                "name": target.name,
                "paths": [str(path) for path in target.paths],
                "measured_bytes": measured,
                "quota_bytes": quota,
                "over_quota": measured > quota,
                "cleanup_safe": target.cleanup_safe,
                "protected": target.protected,
            }
        )
    disk_used = max(0, disk_total_bytes - disk_free_bytes)
    return {
        "profile": CODESPACE_RESOURCE_POLICY.name,
        "heavy_lane": heavy,
        "resources": {
            "free_disk_bytes": disk_free_bytes,
            "total_disk_bytes": disk_total_bytes,
            "used_disk_bytes": disk_used,
            "minimum_free_bytes": CODESPACE_RESOURCE_POLICY.minimum_disk_free_bytes,
            "hard_stop_free_bytes": CODESPACE_RESOURCE_POLICY.stop_disk_free_bytes,
            "normal_storage_ceiling_bytes": CODESPACE_RESOURCE_POLICY.maximum_normal_storage_bytes,
            "heavy_setup_allowed": disk_free_bytes >= CODESPACE_RESOURCE_POLICY.minimum_disk_free_bytes,
            "operations_allowed": disk_free_bytes >= CODESPACE_RESOURCE_POLICY.stop_disk_free_bytes,
            "normal_storage_allowed": disk_used <= CODESPACE_RESOURCE_POLICY.maximum_normal_storage_bytes,
        },
        "caches": rows,
    }


def _is_tracked(repo_root: Path, path: Path) -> bool:
    try:
        relative = path.resolve().relative_to(repo_root)
    except ValueError:
        return False
    result = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", str(relative)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def plan_cleanup(
    repo_root: str | Path,
    targets: Iterable[CacheTarget] | None = None,
    *,
    heavy: bool = False,
) -> list[dict[str, object]]:
    root = Path(repo_root).resolve()
    selected = tuple(targets or default_cache_targets(root))
    report = build_cache_report(root, targets=selected, heavy=heavy)
    by_name = {target.name: target for target in selected}
    plan: list[dict[str, object]] = []
    rows = report.get("caches", ())
    if not isinstance(rows, list):
        return plan
    for row in rows:
        if not isinstance(row, dict) or not row.get("over_quota"):
            continue
        target = by_name[str(row["name"])]
        if target.protected or not target.cleanup_safe:
            continue
        paths = [path for path in target.paths if path.exists()]
        if any(_is_tracked(root, path) for path in paths):
            continue
        plan.append(
            {
                "name": target.name,
                "paths": [str(path) for path in paths],
                "measured_bytes": row["measured_bytes"],
                "quota_bytes": row["quota_bytes"],
            }
        )
    return plan


def apply_cleanup(plan: Sequence[dict[str, object]]) -> list[str]:
    removed: list[str] = []
    for item in plan:
        paths = item.get("paths")
        if not isinstance(paths, list):
            continue
        for raw_path in paths:
            path = Path(str(raw_path))
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.exists() or path.is_symlink():
                path.unlink(missing_ok=True)
            removed.append(str(path))
    return removed
