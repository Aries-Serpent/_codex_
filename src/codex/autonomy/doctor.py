"""Profile-aware fail-closed readiness checks."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol

from .control_plane import (
    CREDENTIAL_ENV_NAMES,
    GovernanceControlPlane,
    GovernanceDenied,
    scrub_subprocess_environment,
)
from .profile import (
    CODESPACE_PROFILE,
    CODESPACE_RESOURCE_POLICY,
    CodespaceCapacity,
    CodespaceResourceProbe,
    LiveCodespaceResourceProbe,
    canonical_profile_name,
)
from .provider import TOKEN_BUDGETS, _is_loopback_http_endpoint, _validate_unix_socket_path


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    passed: bool
    detail: str

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "passed": self.passed,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class HardwareProbeResult:
    peak_vram_gb: float | None = None
    gpu_layers: int | None = None
    cpu_offload: int | None = None
    kv_cache_fit: bool | None = None
    nvme_free_gb: float | None = None
    ram_free_gb: float | None = None
    network_isolated: bool | None = None


class HardwareProbe(Protocol):
    def probe(self) -> HardwareProbeResult:
        """Return measured or explicitly mocked workstation hardware state."""


class LiveHardwareProbe:
    """Live probe; it never converts absence or an unknown peak into a pass."""

    def __init__(self, repo_root: str | Path) -> None:
        self.repo_root = Path(repo_root).resolve()

    def probe(self) -> HardwareProbeResult:
        peak_vram: float | None = None
        gpu_layers: int | None = None
        cpu_offload: int | None = None
        kv_fit: bool | None = None
        # Strict-offline only accepts explicit live measurements.  These fields
        # are populated by the workstation cutover after an actual focused
        # llama.cpp workload, never inferred from a snapshot or environment.
        config = _load_config(self.repo_root)
        profile = _profile_config(config, "offline-workstation")
        if profile:
            peak_value = profile.get("measured_peak_vram_gb", 0.0)
            try:
                measured_peak = (
                    float(peak_value)
                    if isinstance(peak_value, (int, float)) and not isinstance(peak_value, bool)
                    else 0.0
                )
            except (TypeError, ValueError):
                measured_peak = 0.0
            measured_peak_source = str(profile.get("measured_peak_vram_source", "") or "")
            measured_peak_at = str(profile.get("measured_peak_vram_at", "") or "")
            if measured_peak > 0 and measured_peak_source.startswith("live:") and measured_peak_at:
                peak_vram = measured_peak
            measured_gpu_layers = profile.get("measured_gpu_layers")
            if isinstance(measured_gpu_layers, int) and not isinstance(measured_gpu_layers, bool):
                gpu_layers = measured_gpu_layers
            measured_cpu_offload = profile.get("measured_cpu_offload")
            if isinstance(measured_cpu_offload, int) and not isinstance(measured_cpu_offload, bool):
                cpu_offload = measured_cpu_offload
            measured_gpu_source = str(profile.get("measured_gpu_source", "") or "")
            measured_gpu_at = str(profile.get("measured_gpu_at", "") or "")
            if not (measured_gpu_source.startswith("live:") and measured_gpu_at):
                gpu_layers = None
                cpu_offload = None
            kv_value = profile.get("kv_cache_fit")
            kv_source = str(profile.get("kv_cache_fit_source", "") or "")
            kv_at = str(profile.get("kv_cache_fit_at", "") or "")
            if isinstance(kv_value, bool) and kv_source.startswith("live:") and kv_at:
                kv_fit = kv_value

        network_isolated: bool | None = None
        network_source = str(profile.get("network_isolation_source", "") or "")
        network_at = str(profile.get("network_isolation_at", "") or "")
        network_claimed = profile.get("network_isolation_verified") is True
        route_isolated = _live_network_route_isolated()
        if network_claimed and network_source.startswith("live:") and network_at:
            network_isolated = route_isolated

        disk = shutil.disk_usage(self.repo_root)
        nvme_free_gb = disk.free / (1024**3)
        ram_free_gb = _available_memory_gb()
        return HardwareProbeResult(
            peak_vram_gb=peak_vram,
            gpu_layers=gpu_layers,
            cpu_offload=cpu_offload,
            kv_cache_fit=kv_fit,
            nvme_free_gb=nvme_free_gb,
            ram_free_gb=ram_free_gb,
            network_isolated=network_isolated,
        )


@dataclass(frozen=True, slots=True)
class DoctorReport:
    profile: str
    passed: bool
    exit_code: int
    checks: tuple[CheckResult, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "profile": self.profile,
            "passed": self.passed,
            "exit_code": self.exit_code,
            "checks": [check.as_dict() for check in self.checks],
        }


def _available_memory_gb() -> float:
    try:
        values: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0].endswith(":"):
                values[fields[0][:-1]] = int(fields[1]) * 1024
        available = values.get("MemAvailable")
        if available is not None:
            return available / (1024**3)
    except (OSError, ValueError):
        # /proc/meminfo is optional; keep the fallback value on read failures.
        pass
    return 0.0


_CONFIG_ERROR_KEY = "__codex_config_error__"


def _load_config(repo_root: Path) -> dict[str, Any]:
    path = repo_root / ".codex" / "config.toml"
    for component in (path, path.parent):
        if component.is_symlink():
            return {_CONFIG_ERROR_KEY: "config.toml must not contain symlinked components"}
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as handle:
            config = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {_CONFIG_ERROR_KEY: f"config.toml could not be parsed: {type(exc).__name__}"}
    return config if isinstance(config, dict) else {_CONFIG_ERROR_KEY: "config root is invalid"}


def _config_readiness(config: Mapping[str, Any], profile_name: str) -> tuple[bool, str]:
    error = str(config.get(_CONFIG_ERROR_KEY, "") or "").strip()
    if error:
        return False, error
    profiles = config.get("profiles")
    if profiles is None:
        return True, "config is absent or valid; profile defaults apply"
    if not isinstance(profiles, dict):
        return False, "profiles must be a TOML table"
    canonical = canonical_profile_name(profile_name)
    source_name = canonical
    profile = profiles.get(canonical)
    if profile is None and canonical == CODESPACE_PROFILE:
        source_name = "codespace"
        profile = profiles.get(source_name)
    if profile is not None and not isinstance(profile, dict):
        return False, f"profiles.{source_name} must be a TOML table"
    return True, "config syntax and profile shape are valid"


def _live_network_route_isolated() -> bool | None:
    """Return True only when the kernel exposes no non-loopback active route."""

    observed = False
    try:
        for line in Path("/proc/net/route").read_text(encoding="utf-8").splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 4:
                observed = True
                interface = fields[0]
                flags = int(fields[3], 16)
                if interface != "lo" and flags & 0x1:
                    return False
        for line in Path("/proc/net/ipv6_route").read_text(encoding="utf-8").splitlines():
            fields = line.split()
            if fields:
                observed = True
                interface = fields[-1]
                if interface != "lo":
                    return False
    except (OSError, ValueError):
        return None
    return True if observed else None


def _profile_config(config: Mapping[str, Any], name: str) -> dict[str, Any]:
    profiles = config.get("profiles")
    if not isinstance(profiles, dict):
        return {}
    canonical = canonical_profile_name(name)
    profile = profiles.get(canonical)
    if profile is None and canonical == CODESPACE_PROFILE:
        profile = profiles.get("codespace")
    return profile if isinstance(profile, dict) else {}


def _has_symlink_component(path: Path) -> bool:
    current = path.absolute()
    while current != current.parent:
        if current.is_symlink():
            return True
        current = current.parent
    return False


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _fts5_available() -> bool:
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("CREATE VIRTUAL TABLE fts_probe USING fts5(text)")
        connection.execute("INSERT INTO fts_probe(text) VALUES ('probe')")
        connection.execute("SELECT text FROM fts_probe WHERE fts_probe MATCH 'probe'")
        return True
    except sqlite3.Error:
        return False
    finally:
        connection.close()


def _package_import_smoke() -> tuple[bool, str]:
    try:
        with tempfile.TemporaryDirectory(prefix="codex-doctor-import-") as temporary:
            result = subprocess.run(
                (sys.executable, "-I", "-c", "import codex.autonomy.cli"),
                cwd=temporary,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=scrub_subprocess_environment(),
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"isolated codex.autonomy.cli import unavailable: {type(exc).__name__}"
    if result.returncode == 0:
        return True, "isolated codex.autonomy.cli import passed"
    return False, "isolated codex.autonomy.cli import failed"


def _worktree_smoke(repo_hint: Path) -> tuple[bool, str]:
    child_environment = scrub_subprocess_environment()
    try:
        with tempfile.TemporaryDirectory(prefix="codex-doctor-") as temporary:
            repo = Path(temporary) / "repo"
            repo.mkdir()
            for command in (
                ("git", "init", "-b", "main"),
                ("git", "config", "user.email", "doctor@example.invalid"),
                ("git", "config", "user.name", "Codex Doctor"),
            ):
                result = subprocess.run(
                    command,
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                    env=child_environment,
                )
                if result.returncode != 0:
                    return False, f"worktree smoke setup failed: {result.stderr.strip()}"
            (repo / ".gitignore").write_text(
                ".codex/worktrees/\n",
                encoding="utf-8",
            )
            (repo / "sample.txt").write_text("one\n", encoding="utf-8")
            subprocess.run(
                ("git", "add", ".gitignore", "sample.txt"),
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=child_environment,
            )
            commit = subprocess.run(
                ("git", "commit", "-m", "doctor-smoke"),
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=child_environment,
            )
            if commit.returncode != 0:
                return False, f"worktree smoke commit failed: {commit.stderr.strip()}"
            base = subprocess.run(
                ("git", "rev-parse", "HEAD"),
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=child_environment,
            ).stdout.strip()
            worktree = repo / ".codex" / "worktrees" / "doctor"
            worktree.parent.mkdir(parents=True, exist_ok=True)
            added = subprocess.run(
                ("git", "worktree", "add", "--detach", str(worktree), base),
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=child_environment,
            )
            if added.returncode != 0:
                return False, f"worktree smoke add failed: {added.stderr.strip()}"
            removed = subprocess.run(
                ("git", "worktree", "remove", "--force", str(worktree)),
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=child_environment,
            )
            if removed.returncode != 0:
                return False, f"worktree smoke rollback cleanup failed: {removed.stderr.strip()}"
            return True, "detached worktree add/remove smoke passed"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"worktree smoke unavailable: {type(exc).__name__}"


def doctor_codespace(
    repo_root: str | Path,
    *,
    resource_probe: CodespaceResourceProbe | None = None,
) -> DoctorReport:
    """Provider-free readiness gate for the bounded 4-core Codespace profile."""

    root = Path(repo_root).resolve()
    config = _load_config(root)
    probe = resource_probe or LiveCodespaceResourceProbe(root)
    try:
        capacity = probe.probe()
    except Exception:
        capacity = CodespaceCapacity(None, None, None, None, None)
    checks: list[CheckResult] = []
    config_ok, config_detail = _config_readiness(config, CODESPACE_PROFILE)
    checks.append(CheckResult("config_syntax_and_profile", config_ok, config_detail))
    try:
        GovernanceControlPlane(root, profile=CODESPACE_PROFILE).assert_task_within_bounds()
    except GovernanceDenied as exc:
        checks.append(CheckResult("governance_fail_closed", False, str(exc)))
    else:
        checks.append(
            CheckResult("governance_fail_closed", True, "fail-closed governance is active")
        )

    py_ok = sys.version_info >= (3, 12) and sys.version_info < (3, 13)
    checks.append(
        CheckResult(
            "python312",
            py_ok,
            f"Python {sys.version.split()[0]}",
        )
    )
    fts_ok = _fts5_available()
    checks.append(
        CheckResult(
            "sqlite_fts5", fts_ok, "SQLite FTS5 available" if fts_ok else "SQLite FTS5 unavailable"
        )
    )

    git_ok = shutil.which("git") is not None
    worktrees_ok = git_ok
    if git_ok:
        worktree_status = subprocess.run(
            ("git", "worktree", "list"),
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env=scrub_subprocess_environment(),
        )
        worktrees_ok = worktree_status.returncode == 0
    checks.append(
        CheckResult(
            "git_worktrees",
            worktrees_ok,
            "git worktree list succeeded" if worktrees_ok else "git worktree list unavailable",
        )
    )

    command_names = (
        "G0 policy",
        "G1 compileall",
        "G2 test_impact",
        "G3 pytest",
        "G4 security",
        "G5 git",
    )
    command_paths = {
        "G0 policy": importlib.util.find_spec("codex.autonomy.control_plane") is not None,
        "G1 compileall": importlib.util.find_spec("compileall") is not None,
        "G2 test_impact": (root / "scripts" / "ci" / "test_impact.py").is_file(),
        "G3 pytest": importlib.util.find_spec("pytest") is not None,
        "G4 security": (root / "scripts" / "ci" / "verify_secrets_baseline.py").is_file()
        or (root / "scripts" / "ci" / "secrets_findings_formatter.py").is_file(),
        "G5 git": git_ok,
    }
    gate_ok = all(command_paths[name] for name in command_names)
    checks.append(
        CheckResult(
            "g0_g5_commands",
            gate_ok,
            "G0-G5 local commands resolve",
        )
        if gate_ok
        else CheckResult(
            "g0_g5_commands",
            False,
            "missing G0-G5 commands: "
            + ", ".join(name for name in command_names if not command_paths[name]),
        )
    )

    cpu_count = getattr(capacity, "cpu_count", None)
    cpu_ok = (
        isinstance(cpu_count, int)
        and not isinstance(cpu_count, bool)
        and cpu_count >= CODESPACE_RESOURCE_POLICY.minimum_cpu_count
    )
    checks.append(
        CheckResult(
            "measured_cpu_capacity",
            cpu_ok,
            (
                f"measured CPU capacity={cpu_count} (minimum 4)"
                if cpu_count is not None
                else "measured CPU capacity unavailable"
            ),
        )
    )

    memory_total = getattr(capacity, "memory_total_bytes", None)
    memory_ok = (
        isinstance(memory_total, int)
        and not isinstance(memory_total, bool)
        and memory_total >= CODESPACE_RESOURCE_POLICY.minimum_memory_bytes
    )
    checks.append(
        CheckResult(
            "measured_memory_capacity",
            memory_ok,
            (
                f"measured RAM={memory_total / 1024**3:.2f} GiB (nominal 16 GB minimum)"
                if memory_total is not None
                else "measured total RAM unavailable"
            ),
        )
    )

    disk_total = getattr(capacity, "disk_total_bytes", None)
    disk_free = getattr(capacity, "disk_free_bytes", None)
    disk_ok = (
        isinstance(disk_total, int)
        and not isinstance(disk_total, bool)
        and disk_total > 0
        and isinstance(disk_free, int)
        and not isinstance(disk_free, bool)
        and disk_free >= CODESPACE_RESOURCE_POLICY.minimum_disk_free_bytes
    )
    checks.append(
        CheckResult(
            "codespace_disk_headroom",
            disk_ok,
            (
                f"disk total={disk_total / 1024**3:.1f} GiB, free={disk_free / 1024**3:.1f} GiB "
                "(minimum 8 GiB free; hard stop below 6 GiB)"
                if disk_total is not None and disk_free is not None
                else "measured total/free disk capacity unavailable"
            ),
        )
    )

    disk_used = (
        disk_total - disk_free
        if isinstance(disk_total, int)
        and not isinstance(disk_total, bool)
        and isinstance(disk_free, int)
        and not isinstance(disk_free, bool)
        and disk_total >= disk_free
        else None
    )
    storage_ok = (
        disk_used is not None
        and disk_used <= CODESPACE_RESOURCE_POLICY.maximum_normal_storage_bytes
    )
    checks.append(
        CheckResult(
            "codespace_storage_ceiling",
            storage_ok,
            (
                f"measured used storage={disk_used / 1024**3:.1f} GiB (ceiling 24 GiB)"
                if disk_used is not None
                else "measured used storage unavailable"
            ),
        )
    )

    memory_available = getattr(capacity, "memory_available_bytes", None)
    ram_ok = (
        isinstance(memory_available, int)
        and not isinstance(memory_available, bool)
        and memory_available >= CODESPACE_RESOURCE_POLICY.minimum_memory_available_bytes
    )
    checks.append(
        CheckResult(
            "codespace_ram_headroom",
            ram_ok,
            (
                f"{memory_available / 1024**3:.1f} GiB available (minimum 3 GiB)"
                if memory_available is not None
                else "measured available RAM unavailable"
            ),
        )
    )

    codespace = _profile_config(config, CODESPACE_PROFILE)
    worker_value = codespace.get("workers", CODESPACE_RESOURCE_POLICY.maximum_workers)
    workers = (
        worker_value if isinstance(worker_value, int) and not isinstance(worker_value, bool) else 0
    )
    worker_ok = 1 <= workers <= 4
    checks.append(
        CheckResult(
            "codespace_worker_cap",
            worker_ok,
            f"worker concurrency={workers} (maximum 4)",
        )
    )

    warn_rss_mib = codespace.get("warn_rss_mib", 10 * 1024)
    max_rss_mib = codespace.get("max_rss_mib", 12 * 1024)
    rss_ok = (
        isinstance(warn_rss_mib, int)
        and not isinstance(warn_rss_mib, bool)
        and isinstance(max_rss_mib, int)
        and not isinstance(max_rss_mib, bool)
        and 1 <= warn_rss_mib <= max_rss_mib <= 12 * 1024
    )
    checks.append(
        CheckResult(
            "peak_rss_policy",
            rss_ok,
            f"RSS warn={warn_rss_mib} MiB, stop={max_rss_mib} MiB (ceiling 12 GiB)",
        )
    )

    default_context = codespace.get(
        "default_context",
        codespace.get("max_context", CODESPACE_RESOURCE_POLICY.default_context),
    )
    maximum_context = codespace.get("maximum_context", CODESPACE_RESOURCE_POLICY.maximum_context)
    context_ok = default_context in {"4k", "8k"} and maximum_context == "16k"
    checks.append(
        CheckResult(
            "codespace_context_policy",
            context_ok,
            f"default context={default_context}, explicit maximum={maximum_context}",
        )
    )

    requirements = {
        "model": codespace.get("requires_model", False),
        "GGUF": codespace.get("requires_local_gguf", False),
        "GPU": codespace.get("requires_gpu", False),
        "cloud credentials": codespace.get("requires_cloud_credentials", False),
        "running services": codespace.get("requires_running_services", False),
    }
    requirements_ok = all(value is False for value in requirements.values())
    checks.append(
        CheckResult(
            "safety_without_optional_capabilities",
            requirements_ok,
            (
                "model, GGUF, GPU, cloud credentials and running services are not required"
                if requirements_ok
                else "unsafe readiness requirements: "
                + ", ".join(name for name, value in requirements.items() if value is not False)
            ),
        )
    )

    local_model_policy = codespace.get(
        "local_model_policy", "unsupported-larger-machine-only"
    )
    provider_context = codespace.get(
        "provider_context", CODESPACE_RESOURCE_POLICY.default_context
    )
    local_model_benchmark = codespace.get("local_model_benchmark", False)
    provider_ok = (
        local_model_policy == "unsupported-larger-machine-only"
        and provider_context in {"4k", "8k"}
        and local_model_benchmark is False
    )
    checks.append(
        CheckResult(
            "optional_provider_policy",
            provider_ok,
            (
                f"local model={local_model_policy}, provider context={provider_context}, benchmark disabled"
                if provider_ok
                else "14B/local model must be larger-machine-only with 4K-8K default and benchmark disabled"
            ),
        )
    )

    import_ok, import_detail = _package_import_smoke()
    checks.append(CheckResult("package_import_boundary", import_ok, import_detail))

    smoke_ok, smoke_detail = _worktree_smoke(root)
    checks.append(CheckResult("worktree_rollback_smoke", smoke_ok, smoke_detail))

    passed = all(check.passed for check in checks)
    return DoctorReport(
        profile=CODESPACE_PROFILE,
        passed=passed,
        exit_code=0 if passed else 40,
        checks=tuple(checks),
    )


def doctor_strict_offline(
    repo_root: str | Path,
    *,
    hardware_probe: HardwareProbe | None = None,
) -> DoctorReport:
    """Strict workstation release gate; default live probes fail closed."""

    root = Path(repo_root).resolve()
    config = _load_config(root)
    probe = hardware_probe or LiveHardwareProbe(root)
    hardware = probe.probe()
    checks: list[CheckResult] = []
    config_ok, config_detail = _config_readiness(config, "offline-workstation")
    checks.append(CheckResult("config_syntax_and_profile", config_ok, config_detail))
    try:
        GovernanceControlPlane(
            root,
            profile="offline-workstation",
        ).assert_task_within_bounds()
    except GovernanceDenied as exc:
        checks.append(CheckResult("governance_fail_closed", False, str(exc)))
    else:
        checks.append(
            CheckResult("governance_fail_closed", True, "fail-closed governance is active")
        )
    profile = _profile_config(config, "offline-workstation")
    model_value = profile.get("model", {})
    model = model_value if isinstance(model_value, dict) else {}

    repository = str(model.get("repository", "") or "").strip()
    filename = str(model.get("filename", "") or "").strip()
    sha256 = str(model.get("sha256", "") or "").strip().lower()
    local_path_value = str(model.get("local_path", "") or "").strip()
    if local_path_value:
        local_candidate = Path(local_path_value).expanduser()
        local_path = (
            local_candidate.absolute()
            if local_candidate.is_absolute()
            else (root / local_candidate).absolute()
        )
    else:
        local_path = None
    pin_ok = bool(
        repository
        and filename
        and len(sha256) == 64
        and local_path
        and local_path.is_file()
        and not _has_symlink_component(local_path)
    )
    pin_detail = "pinned model repository, filename, SHA256 and local GGUF are present"
    if not pin_ok:
        missing = []
        if not repository:
            missing.append("model.repository")
        if not filename:
            missing.append("model.filename")
        if len(sha256) != 64:
            missing.append("model.sha256")
        if not local_path or not local_path.is_file():
            missing.append("model.local_file")
        pin_detail = "missing or mismatched model metadata: " + ", ".join(missing)
    if pin_ok and local_path is not None:
        try:
            digest = _sha256_file(local_path)
        except OSError:
            pin_ok = False
            pin_detail = "model local file could not be read"
        else:
            if digest != sha256:
                pin_ok = False
                pin_detail = f"GGUF SHA256 mismatch: expected {sha256}, got {digest}"
    checks.append(CheckResult("pinned_model_metadata", pin_ok, pin_detail))

    vram_ok = hardware.peak_vram_gb is not None and hardware.peak_vram_gb < 14.5
    checks.append(
        CheckResult(
            "peak_vram",
            vram_ok,
            (
                f"measured peak VRAM {hardware.peak_vram_gb:.2f} GB"
                if hardware.peak_vram_gb is not None
                else "live peak-VRAM measurement unavailable"
            ),
        )
    )

    gpu_layers = hardware.gpu_layers
    cpu_offload = hardware.cpu_offload
    config_gpu_layers = profile.get("gpu_layers") if isinstance(profile, dict) else None
    config_cpu_offload = profile.get("cpu_offload") if isinstance(profile, dict) else None
    offload_ok = (
        gpu_layers == -1
        and cpu_offload == 0
        and isinstance(config_gpu_layers, int)
        and not isinstance(config_gpu_layers, bool)
        and config_gpu_layers == -1
        and isinstance(config_cpu_offload, int)
        and not isinstance(config_cpu_offload, bool)
        and config_cpu_offload == 0
    )
    checks.append(
        CheckResult(
            "gpu_layers_zero_cpu_offload",
            offload_ok,
            "100% GPU layers and zero CPU offload configured",
        )
        if offload_ok
        else CheckResult(
            "gpu_layers_zero_cpu_offload",
            False,
            "100% GPU layers/zero CPU offload is not proven",
        )
    )

    context_name = str(profile.get("context", "16k"))
    context_ok = context_name in TOKEN_BUDGETS
    kv_ok = hardware.kv_cache_fit is True
    fit_ok = context_ok and kv_ok
    checks.append(
        CheckResult(
            "context_kv_fit",
            fit_ok,
            (
                f"{context_name} budget present; mocked KV-fit probe passed"
                if fit_ok
                else f"{context_name} context/KV-fit is not proven"
            ),
        )
    )

    fts_ok = _fts5_available()
    git_ok = shutil.which("git") is not None
    compiler_ok = (
        shutil.which("python") is not None and importlib.util.find_spec("pytest") is not None
    )
    local_tools_ok = fts_ok and git_ok and compiler_ok
    checks.append(
        CheckResult(
            "sqlite_git_local_compilers",
            local_tools_ok,
            (
                "SQLite FTS5, Git worktrees and local Python/pytest present"
                if local_tools_ok
                else "SQLite FTS5/Git/local compilers/test runner missing"
            ),
        )
    )

    unix_socket = str(profile.get("unix_socket", "") or "").strip()
    endpoint = str(profile.get("llm_endpoint", "") or "").strip()
    unix_socket_ok = False
    if unix_socket:
        try:
            validated_socket = _validate_unix_socket_path(unix_socket, repo_root)
            unix_socket_ok = validated_socket.is_socket()
        except RuntimeError:
            unix_socket_ok = False
    endpoint_ok = _is_loopback_http_endpoint(endpoint) if endpoint else False
    endpoint_ok = unix_socket_ok or endpoint_ok
    checks.append(
        CheckResult(
            "loopback_inference_endpoint",
            endpoint_ok,
            f"loopback endpoint {endpoint or unix_socket}",
        )
        if endpoint_ok
        else CheckResult(
            "loopback_inference_endpoint",
            False,
            "loopback or Unix-socket inference endpoint missing",
        )
    )

    external_proxy = any(
        os.getenv(name)
        for name in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        )
    )
    no_proxy_star = os.getenv("NO_PROXY") == "*" or os.getenv("no_proxy") == "*"
    offline_flags = os.getenv("HF_HUB_OFFLINE") == "1" and os.getenv("TRANSFORMERS_OFFLINE") == "1"
    route_measured = hardware.network_isolated is True
    route_environment_ok = (not external_proxy or no_proxy_star) and offline_flags
    network_ok = route_measured and route_environment_ok
    network_detail = "live route probe confirms isolation and offline flags are set"
    if not route_measured:
        network_detail = "live network-isolation measurement unavailable or external route detected"
    elif not route_environment_ok:
        network_detail = "external proxy route or missing offline verification flags"
    checks.append(
        CheckResult(
            "verification_network_isolation",
            network_ok,
            network_detail,
        )
    )

    local_commands = (
        shutil.which("python") is not None
        and shutil.which("git") is not None
        and importlib.util.find_spec("pytest") is not None
        and (root / "scripts" / "ci" / "test_impact.py").is_file()
    )
    checks.append(
        CheckResult(
            "local_verification_commands",
            local_commands,
            "local verification commands resolve",
        )
    )

    smoke_ok, smoke_detail = _worktree_smoke(root)
    checks.append(CheckResult("worktree_gate_rollback_smoke", smoke_ok, smoke_detail))

    nvme_free_gb = hardware.nvme_free_gb
    if nvme_free_gb is None:
        nvme_free_gb = shutil.disk_usage(root).free / (1024**3)
    nvme_ok = nvme_free_gb >= 100.0
    checks.append(
        CheckResult(
            "nvme_headroom",
            nvme_ok,
            f"{nvme_free_gb:.1f} GB free (minimum 100 GB)",
        )
    )

    ram_free_gb = hardware.ram_free_gb
    if ram_free_gb is None:
        ram_free_gb = _available_memory_gb()
    ram_ok = ram_free_gb >= 8.0
    checks.append(
        CheckResult(
            "ram_headroom",
            ram_ok,
            f"{ram_free_gb:.1f} GB available (minimum 8 GB)",
        )
    )

    present = [name for name in CREDENTIAL_ENV_NAMES if os.getenv(name)]
    credentials_ok = not present
    checks.append(
        CheckResult(
            "zero_github_cloud_credentials",
            credentials_ok,
            "zero GitHub/cloud credentials required",
        )
        if credentials_ok
        else CheckResult(
            "zero_github_cloud_credentials",
            False,
            "cloud credential environment variables present: " + ", ".join(present),
        )
    )

    passed = all(check.passed for check in checks)
    return DoctorReport(
        profile="offline-workstation",
        passed=passed,
        exit_code=0 if passed else 40,
        checks=tuple(checks),
    )
