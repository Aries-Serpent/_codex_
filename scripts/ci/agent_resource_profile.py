#!/usr/bin/env python3
"""Bound repository workers on the current runner; runner labels are recommendations."""

from __future__ import annotations

import argparse
import json
import os
import re
import resource
from dataclasses import asdict, dataclass
from pathlib import Path

MIB = 1024 * 1024
CONSTRAINED_MEMORY_MIB = 8 * 1024
CRITICAL_MEMORY_MIB = 4 * 1024
CONSTRAINED_PROCESS_SLOTS = 512
CRITICAL_PROCESS_SLOTS = 128
RUNNER_LABEL = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


@dataclass(frozen=True)
class ResourceCapacity:
    """Resource headroom visible to the current runner."""

    memory_available_mib: int | None
    cpu_count: int | None
    process_slots: int | None


@dataclass(frozen=True)
class ResourceDecision:
    """Runtime limits and a recommendation for a future authorized runner selection."""

    mode: str
    runner_profile: str
    larger_runner_required: bool
    agent_workers: int
    dependency_graph_workers: int
    dependency_graph_serialized: bool
    pytest_workers: int
    npm_jobs: int
    gomaxprocs: int
    node_heap_mib: int
    max_node_heap_mib: int


def _read_integer(path: Path) -> int | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    if value in {"max", ""}:
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _cgroup_values(name: str) -> tuple[int | None, int | None]:
    root = Path("/sys/fs/cgroup")
    if name == "memory":
        candidates = (
            (root / "memory.max", root / "memory.current"),
            (
                root / "memory" / "memory.limit_in_bytes",
                root / "memory" / "memory.usage_in_bytes",
            ),
        )
    else:
        candidates = (
            (root / "pids.max", root / "pids.current"),
            (root / "pids" / "pids.max", root / "pids" / "pids.current"),
        )
    for limit_path, current_path in candidates:
        limit = _read_integer(limit_path)
        current = _read_integer(current_path)
        if name == "memory" and limit is not None and limit >= 2**60:
            continue
        if limit is not None and current is not None:
            return limit, current
    return None, None


def _memory_available_mib() -> int | None:
    host_available: int | None = None
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                host_available = int(line.split()[1]) // 1024
                break
    except (OSError, ValueError, IndexError):
        host_available = None

    limit, current = _cgroup_values("memory")
    cgroup_available = (
        max(0, limit - current) // MIB if limit is not None and current is not None else None
    )
    values = [value for value in (host_available, cgroup_available) if value is not None]
    return min(values) if values else None


def _process_slots() -> int | None:
    limit, current = _cgroup_values("pids")
    if limit is not None and current is not None:
        return max(0, limit - current)

    try:
        soft_limit, _ = resource.getrlimit(resource.RLIMIT_NPROC)
    except (AttributeError, OSError, ValueError):
        return None
    if soft_limit == resource.RLIM_INFINITY:
        return None

    try:
        process_count = sum(entry.name.isdigit() for entry in Path("/proc").iterdir())
    except OSError:
        process_count = 0
    return max(0, int(soft_limit) - process_count)


def _cpu_count() -> int | None:
    try:
        affinity_count: int | None = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        affinity_count = None
    available = affinity_count or os.cpu_count()
    if not available:
        return None

    quota_files = (
        (Path("/sys/fs/cgroup/cpu.max"), None),
        (
            Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
            Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us"),
        ),
    )
    for quota_path, period_path in quota_files:
        try:
            if period_path is None:
                quota, period = quota_path.read_text(encoding="utf-8").split()
                if quota == "max":
                    continue
                quota_value, period_value = int(quota), int(period)
            else:
                quota_value = int(quota_path.read_text(encoding="utf-8").strip())
                period_value = int(period_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if quota_value > 0 and period_value > 0:
            available = min(available, max(1, quota_value // period_value))
            break
    return available


def probe_capacity() -> ResourceCapacity:
    """Read memory, CPU, and process headroom from the current Linux runner."""
    return ResourceCapacity(
        memory_available_mib=_memory_available_mib(),
        cpu_count=_cpu_count(),
        process_slots=_process_slots(),
    )


def choose_resource_profile(
    capacity: ResourceCapacity,
    *,
    current_runner_profile: str,
    high_headroom_runner_profile: str | None = None,
) -> ResourceDecision:
    """Bound local work and optionally recommend a future runner on critical limits."""
    constrained = (
        capacity.memory_available_mib is None
        or capacity.cpu_count is None
        or capacity.process_slots is None
        or capacity.memory_available_mib < CONSTRAINED_MEMORY_MIB
        or capacity.cpu_count < 4
        or capacity.process_slots < CONSTRAINED_PROCESS_SLOTS
    )
    critical = (
        (
            capacity.memory_available_mib is not None
            and capacity.memory_available_mib < CRITICAL_MEMORY_MIB
        )
        or (capacity.cpu_count is not None and capacity.cpu_count <= 2)
        or (capacity.process_slots is not None and capacity.process_slots < CRITICAL_PROCESS_SLOTS)
    )
    runner_profile = current_runner_profile
    larger_runner_required = critical
    if (
        critical
        and high_headroom_runner_profile
        and high_headroom_runner_profile != current_runner_profile
    ):
        runner_profile = high_headroom_runner_profile

    bounded = not constrained
    return ResourceDecision(
        mode="bounded" if bounded else "serialized",
        runner_profile=runner_profile,
        larger_runner_required=larger_runner_required,
        agent_workers=1,
        dependency_graph_workers=1,
        dependency_graph_serialized=True,
        pytest_workers=2 if bounded else 1,
        npm_jobs=1,
        gomaxprocs=1,
        node_heap_mib=512,
        max_node_heap_mib=1024,
    )


def _validate_runner_profile(profile: str) -> str:
    if not RUNNER_LABEL.fullmatch(profile):
        raise ValueError("runner profiles must be a single valid runner label")
    return profile


def _append_output(path: Path, values: dict[str, str]) -> None:
    with path.open("a", encoding="utf-8") as output:
        for key, value in values.items():
            output.write(f"{key}={value}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github-output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--github-env", type=Path, help="Export limits to subsequent setup steps")
    parser.add_argument("--current-runner-profile", required=True)
    parser.add_argument("--high-headroom-runner-profile", default="")
    args = parser.parse_args()

    current_profile = _validate_runner_profile(args.current_runner_profile)
    high_profile = (
        _validate_runner_profile(args.high_headroom_runner_profile)
        if args.high_headroom_runner_profile
        else None
    )
    capacity = probe_capacity()
    decision = choose_resource_profile(
        capacity,
        current_runner_profile=current_profile,
        high_headroom_runner_profile=high_profile,
    )
    outputs = {
        "runner_profile": decision.runner_profile,
        "resource_mode": decision.mode,
        "larger_runner_required": str(decision.larger_runner_required).lower(),
        "agent_workers": str(decision.agent_workers),
        "npm_jobs": str(decision.npm_jobs),
        "gomaxprocs": str(decision.gomaxprocs),
        "node_heap_mib": str(decision.node_heap_mib),
        "resource_capacity": json.dumps(asdict(capacity), sort_keys=True),
    }
    _append_output(args.github_output, outputs)
    if args.github_env:
        _append_output(args.github_env, {
            "COPILOT_AGENT_WORKERS": str(decision.agent_workers),
            "CODEX_PYTEST_WORKERS": str(decision.pytest_workers),
            "npm_config_jobs": str(decision.npm_jobs),
            "GOMAXPROCS": str(decision.gomaxprocs),
            # NODE_OPTIONS cannot use GITHUB_ENV; the workflow consumes the
            # node_heap_mib output explicitly as step-local NODE_OPTIONS.
            "CARGO_BUILD_JOBS": "1",
            "MAKEFLAGS": "-j1",
            "UV_CONCURRENT_BUILDS": "1",
            "UV_CONCURRENT_DOWNLOADS": "1",
            "UV_THREADPOOL_SIZE": "1",
            "RAYON_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        })

    with args.summary.open("a", encoding="utf-8") as summary:
        summary.write("## Copilot runtime resource profile\n\n")
        summary.write(
            f"- Available capacity: `{asdict(capacity)}`\n"
            f"- Mode: **{decision.mode}**; agent workers: "
            f"`{decision.agent_workers}`. These limits configure repository/tool "
            "processes, not GitHub's agent scheduler. Dependency-graph runtime "
            "concurrency is not configured by this helper.\n"
            f"- Already selected runner label: `{current_profile}`.\n"
        )
        if decision.larger_runner_required and decision.runner_profile == current_profile:
            summary.write(
                "- Critical headroom detected; configure "
                "an authorized runner label in the setup job's `runs-on` for a "
                "future run. This run uses serialized work; no rescheduling occurs.\n"
            )
        elif decision.larger_runner_required:
            summary.write(
                f"- Future-run recommendation only: `{decision.runner_profile}`. "
                "No entitlement is verified and this running job is not migrated.\n"
            )
    print(f"Runtime limits: {decision.mode}; already selected runner: {current_profile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
