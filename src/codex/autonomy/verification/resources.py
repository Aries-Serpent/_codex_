"""Measured CPU, RAM, disk, and RSS budgets for deterministic verification."""

from __future__ import annotations

import resource
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from ..control_plane import GovernanceDenied
from ..profile import CODESPACE_RESOURCE_POLICY, GIB, CodespaceCapacity, LiveCodespaceResourceProbe


class CodespaceProbe(Protocol):
    def probe(self) -> CodespaceCapacity: ...


RssProbe = Callable[[], tuple[int | None, int | None]]


@dataclass(frozen=True, slots=True)
class ResourceReport:
    allowed: bool
    cpu_count: int | None
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    disk_total_bytes: int | None
    disk_free_bytes: int | None
    process_peak_rss_bytes: int | None
    system_rss_bytes: int | None
    issues: tuple[str, ...]
    warnings: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "cpu_count": self.cpu_count,
            "memory_total_bytes": self.memory_total_bytes,
            "memory_available_bytes": self.memory_available_bytes,
            "disk_total_bytes": self.disk_total_bytes,
            "disk_free_bytes": self.disk_free_bytes,
            "process_peak_rss_bytes": self.process_peak_rss_bytes,
            "system_rss_bytes": self.system_rss_bytes,
            "issues": list(self.issues),
            "warnings": list(self.warnings),
        }


def process_system_rss() -> tuple[int | None, int | None]:
    """Report Linux child-process peak RSS and aggregate live process RSS separately."""

    try:
        process_rss = (
            max(
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
            )
            * 1024
        )
    except (AttributeError, OSError, ValueError):
        process_rss = None

    total_rss = 0
    observed = 0
    try:
        for process in Path("/proc").iterdir():
            if not process.name.isdigit():
                continue
            try:
                for line in (process / "status").read_text(encoding="utf-8").splitlines():
                    if line.startswith("VmRSS:"):
                        fields = line.split()
                        if len(fields) >= 2:
                            total_rss += int(fields[1]) * 1024
                            observed += 1
                        break
            except (OSError, ValueError, UnicodeError):
                continue
    except OSError:
        # /proc is optional; retain the already measured self/child RSS.
        pass
    return process_rss, total_rss if observed else None


class ResourceGuard:
    """Fail closed when a verification operation exceeds the Codespace budget."""

    def __init__(
        self,
        repo_root: str | Path,
        *,
        probe: CodespaceProbe | None = None,
        rss_probe: RssProbe | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.probe = probe or LiveCodespaceResourceProbe(self.repo_root)
        self.rss_probe = rss_probe or process_system_rss

    def check(self) -> ResourceReport:
        try:
            capacity = self.probe.probe()
        except Exception:
            capacity = CodespaceCapacity(None, None, None, None, None)
        try:
            process_peak_rss, system_rss = self.rss_probe()
        except Exception:
            process_peak_rss, system_rss = None, None

        cpu = getattr(capacity, "cpu_count", None)
        memory_total = getattr(capacity, "memory_total_bytes", None)
        memory_available = getattr(capacity, "memory_available_bytes", None)
        disk_total = getattr(capacity, "disk_total_bytes", None)
        disk_free = getattr(capacity, "disk_free_bytes", None)
        issues: list[str] = []
        warnings: list[str] = []

        if not isinstance(cpu, int) or isinstance(cpu, bool):
            issues.append("measured CPU capacity unavailable")
        elif cpu < CODESPACE_RESOURCE_POLICY.minimum_cpu_count:
            issues.append(f"measured CPU capacity {cpu} is below 4")
        if not isinstance(memory_total, int) or isinstance(memory_total, bool):
            issues.append("measured total RAM unavailable")
        elif memory_total < CODESPACE_RESOURCE_POLICY.minimum_memory_bytes:
            issues.append("measured total RAM is below the nominal 16 GB profile")
        if not isinstance(memory_available, int) or isinstance(memory_available, bool):
            issues.append("measured available RAM unavailable")
        elif memory_available < CODESPACE_RESOURCE_POLICY.minimum_memory_available_bytes:
            issues.append("measured available RAM is below the 3 GiB stop threshold")
        if not isinstance(disk_total, int) or isinstance(disk_total, bool) or disk_total <= 0:
            issues.append("measured total disk capacity unavailable")
        if not isinstance(disk_free, int) or isinstance(disk_free, bool):
            issues.append("measured free disk unavailable")
        elif disk_free < CODESPACE_RESOURCE_POLICY.stop_disk_free_bytes:
            issues.append("measured free disk is below the 6 GiB hard stop")
        elif disk_free < CODESPACE_RESOURCE_POLICY.minimum_disk_free_bytes:
            warnings.append("measured free disk is below the 8 GiB reserve")
        if not isinstance(process_peak_rss, int) or isinstance(process_peak_rss, bool):
            issues.append("process peak RSS unavailable")
        elif process_peak_rss > CODESPACE_RESOURCE_POLICY.maximum_rss_bytes:
            issues.append("process peak RSS exceeds the 12 GiB stop threshold")
        elif process_peak_rss > CODESPACE_RESOURCE_POLICY.warning_rss_bytes:
            warnings.append("process peak RSS exceeds the 10 GiB warning threshold")
        if not isinstance(system_rss, int) or isinstance(system_rss, bool):
            issues.append("system RSS unavailable")
        elif system_rss > CODESPACE_RESOURCE_POLICY.maximum_rss_bytes:
            issues.append("system RSS exceeds the 12 GiB stop threshold")
        elif system_rss > CODESPACE_RESOURCE_POLICY.warning_rss_bytes:
            warnings.append("system RSS exceeds the 10 GiB warning threshold")

        return ResourceReport(
            allowed=not issues,
            cpu_count=cpu,
            memory_total_bytes=memory_total,
            memory_available_bytes=memory_available,
            disk_total_bytes=disk_total,
            disk_free_bytes=disk_free,
            process_peak_rss_bytes=process_peak_rss,
            system_rss_bytes=system_rss,
            issues=tuple(issues),
            warnings=tuple(warnings),
        )

    def require(self) -> ResourceReport:
        report = self.check()
        if not report.allowed:
            raise GovernanceDenied("; ".join(report.issues))
        return report
