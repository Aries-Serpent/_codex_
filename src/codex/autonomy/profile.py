"""Measured resource policy for the bounded Codespace autonomy profile."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

GIB = 1024**3
MIB = 1024**2
CODESPACE_PROFILE = "github-codespace-4c"
LEGACY_CODESPACE_PROFILE = "codespace"
PROFILE_ALIASES = {LEGACY_CODESPACE_PROFILE: CODESPACE_PROFILE}


@dataclass(frozen=True, slots=True)
class CodespaceResourcePolicy:
    name: str = CODESPACE_PROFILE
    minimum_cpu_count: int = 4
    minimum_memory_bytes: int = int(14.5 * GIB)
    minimum_disk_free_bytes: int = 8 * GIB
    stop_disk_free_bytes: int = 6 * GIB
    minimum_memory_available_bytes: int = 3 * GIB
    maximum_workers: int = 4
    maximum_pytest_workers: int = 2
    maximum_dependency_workers: int = 1
    warning_rss_bytes: int = 10 * GIB
    maximum_rss_bytes: int = 12 * GIB
    maximum_normal_storage_bytes: int = 24 * GIB
    default_context: str = "8k"
    maximum_context: str = "16k"


CODESPACE_RESOURCE_POLICY = CodespaceResourcePolicy()


@dataclass(frozen=True, slots=True)
class CodespaceCapacity:
    cpu_count: int | None
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    disk_total_bytes: int | None
    disk_free_bytes: int | None
    memory_current_bytes: int | None = None


class CodespaceResourceProbe(Protocol):
    def probe(self) -> CodespaceCapacity:
        """Return measured capacity without inventing fallback values."""


def canonical_profile_name(name: str) -> str:
    return PROFILE_ALIASES.get(name, name)


def _read_integer(path: Path) -> int | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    if not value or value == "max":
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _cpu_count() -> int | None:
    candidates: list[int] = []
    try:
        candidates.append(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        # Affinity APIs are optional; other capacity probes remain authoritative.
        pass
    if os.cpu_count():
        candidates.append(int(os.cpu_count() or 0))
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text(encoding="utf-8").split()
        if quota != "max" and int(quota) > 0 and int(period) > 0:
            candidates.append(max(1, int(quota) // int(period)))
    except (OSError, UnicodeError, ValueError):
        # Cgroup quota is optional and malformed values must remain unknown.
        pass
    measured = [value for value in candidates if value > 0]
    return min(measured) if measured else None


def _memory_bytes() -> tuple[int | None, int | None, int | None]:
    total: int | None = None
    available: int | None = None
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, separator, raw_value = line.partition(":")
            if not separator:
                continue
            fields = raw_value.split()
            if not fields:
                continue
            value = int(fields[0]) * 1024
            if key == "MemTotal":
                total = value
            elif key == "MemAvailable":
                available = value
    except (OSError, UnicodeError, ValueError):
        return None, None, None

    limit = _read_integer(Path("/sys/fs/cgroup/memory.max"))
    current = _read_integer(Path("/sys/fs/cgroup/memory.current"))
    if limit is not None and limit > 0 and limit < 2**60:
        total = min(total, limit) if total is not None else limit
        if current is not None:
            cgroup_available = max(0, limit - current)
            available = (
                min(available, cgroup_available) if available is not None else cgroup_available
            )
    return total, available, current


class LiveCodespaceResourceProbe:
    """Read Linux CPU, memory, and disk capacity without cached estimates."""

    def __init__(self, repo_root: str | Path) -> None:
        self.repo_root = Path(repo_root).resolve()

    def probe(self) -> CodespaceCapacity:
        memory_total, memory_available, memory_current = _memory_bytes()
        try:
            disk = shutil.disk_usage(self.repo_root)
            disk_total: int | None = int(disk.total)
            disk_free: int | None = int(disk.free)
        except OSError:
            disk_total = None
            disk_free = None
        return CodespaceCapacity(
            cpu_count=_cpu_count(),
            memory_total_bytes=memory_total,
            memory_available_bytes=memory_available,
            disk_total_bytes=disk_total,
            disk_free_bytes=disk_free,
            memory_current_bytes=memory_current,
        )
