"""Fail-closed governance control plane for autonomous repository operations."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence


class GovernanceDenied(RuntimeError):
    """Raised when an operation is prohibited by the fail-closed control plane."""


@dataclass(frozen=True, slots=True)
class TaskLimits:
    """Executable bounds for one autonomous task."""

    max_patch_attempts: int = 3
    max_healing_passes: int = 2
    max_tool_failures: int = 5
    max_wall_seconds: int = 20 * 60
    max_changed_lines: int = 1_000
    max_changed_files: int = 20
    model_failure_threshold: int = 3
    model_recovery_seconds: int = 10 * 60
    executor_failure_threshold: int = 5
    executor_recovery_seconds: int = 5 * 60


@dataclass(slots=True)
class CircuitBreaker:
    """Small closed/open/half-open circuit with exactly one half-open probe."""

    name: str
    failure_threshold: int
    recovery_seconds: int
    failures: int = 0
    state: str = "closed"
    opened_at: float | None = None
    half_open_probe_used: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _clock: Callable[[], float] = field(default=time.monotonic, init=False, repr=False)

    def _get_state_locked(self) -> str:
        if self.state == "open":
            assert self.opened_at is not None
            if (self._clock() - self.opened_at) >= self.recovery_seconds:
                self.state = "half_open"
                self.half_open_probe_used = False
        return self.state

    def can_call(self) -> bool:
        with self._lock:
            state = self._get_state_locked()
            if state == "closed":
                return True
            if state == "open":
                return False
            if state == "half_open" and not self.half_open_probe_used:
                self.half_open_probe_used = True
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.state = "closed"
            self.opened_at = None
            self.half_open_probe_used = False

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.state == "half_open" or self.failures >= self.failure_threshold:
                self.state = "open"
                self.opened_at = self._clock()
                self.half_open_probe_used = False

    def reset(self) -> None:
        with self._lock:
            self.failures = 0
            self.state = "closed"
            self.opened_at = None
            self.half_open_probe_used = False


@dataclass(frozen=True, slots=True)
class CycleOutcome:
    """Measured result of one complete G0-G5 evaluation cycle."""

    failing_assertions: int
    highest_passing_gate: int
    failed_previously_passing_gates: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class PatchAttempt:
    """Immutable description of a deterministic candidate diff."""

    diff_text: str
    diff_hash: str
    changed_files: tuple[str, ...]
    changed_lines: int


_FORBIDDEN_COMPONENTS = {
    ".git",
    "governance",
    "governance/",
}
_SECRET_FILENAME_RE = re.compile(
    r"(?:^|/)(?:\.env(?:\..*)?|.*(?:secret|credential|token|private[_-]?key).*)$",
    re.IGNORECASE,
)
_SECRET_EXTENSION_RE = re.compile(r"\.(?:pem|key|p12|pfx|jks|kdbx)$", re.IGNORECASE)
_SHELL_META_RE = re.compile(r"[;&|`<>]|\$\(|\b(?:rm|sudo|curl|wget|ssh|scp)\b")
_TASK_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def validate_task_id(task_id: str) -> str:
    """Return a bounded task ID that cannot escape runtime directories."""

    if not isinstance(task_id, str) or _TASK_ID_RE.fullmatch(task_id) is None:
        raise GovernanceDenied("task ID must be 1-128 path-safe ASCII characters")
    return task_id


class GovernanceControlPlane:
    """Single executable choke point for policy, subprocesses, patches, and mutations."""

    def __init__(
        self,
        repo_root: str | Path,
        *,
        profile: str = "codespace",
        limits: TaskLimits | None = None,
        task_id: str = "task",
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.profile = profile
        self._governance_config_valid = True
        effective_limits = (
            limits if limits is not None else self._load_governance_limits(TaskLimits())
        )
        self.limits = effective_limits
        self.task_id = validate_task_id(task_id)
        self.started_monotonic = clock() if clock is not None else time.monotonic()
        self._clock = clock or time.monotonic
        self.patch_attempts = 0
        self.healing_passes = 0
        self.tool_failures = 0
        self.consecutive_no_improvement = 0
        self.last_cycle: CycleOutcome | None = None
        self.oscillation_counts: dict[tuple[str, str], int] = {}
        self._seen_patch_hashes: set[str] = set()
        self.model_circuit = CircuitBreaker(
            "model",
            effective_limits.model_failure_threshold,
            effective_limits.model_recovery_seconds,
        )
        self.executor_circuit = CircuitBreaker(
            "executor",
            effective_limits.executor_failure_threshold,
            effective_limits.executor_recovery_seconds,
        )
        self.safe_mode = self._load_safe_mode()

    def _load_governance_limits(self, defaults: TaskLimits) -> TaskLimits:
        """Load only bounded, fail-closed governance values from local TOML."""

        config_path = self.repo_root / ".codex" / "config.toml"
        if not config_path.is_file():
            return defaults
        try:
            with config_path.open("rb") as handle:
                data = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError):
            self._governance_config_valid = False
            return defaults
        governance = data.get("governance")
        if not isinstance(governance, dict):
            return defaults

        def bounded_int(name: str, default: int, maximum: int) -> int:
            value = governance.get(name)
            if value is None:
                return default
            if isinstance(value, bool) or not isinstance(value, int):
                self._governance_config_valid = False
                return default
            if value < 1 or value > maximum:
                self._governance_config_valid = False
                return default
            return value

        return TaskLimits(
            max_patch_attempts=bounded_int("max_patch_attempts", defaults.max_patch_attempts, 3),
            max_healing_passes=bounded_int("max_healing_passes", defaults.max_healing_passes, 2),
            max_tool_failures=bounded_int("max_tool_failures", defaults.max_tool_failures, 5),
            max_wall_seconds=bounded_int("max_wall_seconds", defaults.max_wall_seconds, 20 * 60),
            max_changed_lines=bounded_int("max_changed_lines", defaults.max_changed_lines, 1_000),
            max_changed_files=bounded_int("max_changed_files", defaults.max_changed_files, 20),
            model_failure_threshold=3,
            model_recovery_seconds=10 * 60,
            executor_failure_threshold=5,
            executor_recovery_seconds=5 * 60,
        )

    def _load_safe_mode(self) -> bool:
        config_path = self.repo_root / ".codex" / "config.toml"
        if config_path.is_file():
            try:
                with config_path.open("rb") as handle:
                    data = tomllib.load(handle)
                governance = data.get("governance", {})
                if isinstance(governance, dict) and "safe_mode" in governance:
                    safe_mode = str(governance["safe_mode"]).lower()
                    if safe_mode not in {"true", "fail_closed", "strict"}:
                        return False
                    return self._governance_config_valid
            except (OSError, tomllib.TOMLDecodeError):
                return False

        legacy = self.repo_root / ".codex" / "autonomous_agent.yaml"
        if legacy.is_file():
            try:
                text = legacy.read_text(encoding="utf-8")
                match = re.search(
                    r"autonomous_actions_enabled\s*:\s*(true|false)",
                    text,
                    re.IGNORECASE,
                )
                if match:
                    # Legacy flags are never an allow-by-itself.  SAFE_MODE remains
                    # fail-closed unless a valid canonical TOML governance block
                    # explicitly names it.
                    return False
            except OSError:
                return False
        return not config_path.is_file()

    def wall_time_exceeded(self) -> bool:
        elapsed = self._clock() - self.started_monotonic
        return elapsed >= self.limits.max_wall_seconds

    def assert_task_within_bounds(self) -> None:
        if not self.safe_mode:
            raise GovernanceDenied("SAFE_MODE fail-closed control plane is not active")
        if not self._governance_config_valid:
            raise GovernanceDenied("governance configuration is invalid")
        if self.wall_time_exceeded():
            raise GovernanceDenied("task wall-time limit of 20 minutes exceeded")
        if self.patch_attempts > self.limits.max_patch_attempts:
            raise GovernanceDenied("maximum patch-attempt count exceeded")
        if self.healing_passes > self.limits.max_healing_passes:
            raise GovernanceDenied("maximum healing-pass count exceeded")
        if self.tool_failures > self.limits.max_tool_failures:
            raise GovernanceDenied("maximum tool-failure count exceeded")
        if self.consecutive_no_improvement >= 2:
            raise GovernanceDenied("two consecutive cycles without improvement")
        if self.executor_circuit.state == "open":
            raise GovernanceDenied(f"executor circuit '{self.executor_circuit.name}' is open")
        if self.profile == "offline-workstation" and self.model_circuit.state == "open":
            raise GovernanceDenied(f"model circuit '{self.model_circuit.name}' is open")

    def validate_mutation(self, path: str | Path, *, worktree: str | Path | None = None) -> str:
        raw = str(path).replace("\\", "/")
        candidate = Path(raw)
        if worktree is not None:
            worktree_root = Path(worktree).resolve()
            if not candidate.is_absolute():
                lexical = worktree_root / candidate
            else:
                lexical = candidate
        else:
            lexical = candidate if candidate.is_absolute() else (self.repo_root / candidate)
        lexical = lexical.absolute()
        for parent in (lexical, *lexical.parents):
            if parent == Path(parent.anchor):
                break
            if parent.is_symlink():
                raise GovernanceDenied("symlink mutations are prohibited")
        candidate = lexical.resolve(strict=False)
        if worktree is not None:
            worktree_root = Path(worktree).resolve()
            if candidate != worktree_root and worktree_root not in candidate.parents:
                raise GovernanceDenied("autonomous mutation outside the task worktree")
            relative = candidate.relative_to(worktree_root).as_posix()
        else:
            if candidate != self.repo_root and self.repo_root not in candidate.parents:
                raise GovernanceDenied("autonomous mutation outside the repository")
            relative = candidate.relative_to(self.repo_root).as_posix()
        parts = {part.lower() for part in relative.lower().split("/") if part}
        if ".git" in parts or any(part in _FORBIDDEN_COMPONENTS for part in parts):
            raise GovernanceDenied("hard-blocked governance or Git path")
        if relative.startswith("governance/") or relative.startswith(".git/"):
            raise GovernanceDenied("hard-blocked governance or Git path")
        if _SECRET_FILENAME_RE.search(relative) or _SECRET_EXTENSION_RE.search(relative):
            raise GovernanceDenied("hard-blocked secret or credential path")
        if candidate.is_symlink():
            raise GovernanceDenied("symlink mutations are prohibited")
        return relative

    def validate_subprocess(self, command: Sequence[str]) -> tuple[str, ...]:
        """Allow only non-shell repository and verification commands."""

        if not command:
            raise GovernanceDenied("empty subprocess is prohibited")
        argv = tuple(str(arg) for arg in command)
        joined = " ".join(argv)
        if "\n" in joined or "\r" in joined or _SHELL_META_RE.search(joined):
            raise GovernanceDenied("shell metacharacters and network commands are prohibited")

        executable_path = Path(argv[0])
        if executable_path.parent != Path("."):
            raise GovernanceDenied("subprocess executable must be resolved by PATH")
        executable = executable_path.name.lower()
        allowed = {
            "git",
            "python",
            "python3",
            "pytest",
            "ruff",
            "pre-commit",
            "nox",
            "bash",
        }
        if executable not in allowed:
            raise GovernanceDenied(f"subprocess executable not allowlisted: {executable}")
        if executable in {"python", "python3"}:
            if len(argv) < 2:
                raise GovernanceDenied("Python requires an explicit module or repository script")
            if argv[1] in {"-c", "-"}:
                raise GovernanceDenied("Python inline code is not allowlisted")
            if argv[1] == "-m":
                if len(argv) < 3 or argv[2] not in {
                    "codex.autonomy.cli",
                    "compileall",
                    "py_compile",
                    "pytest",
                    "ruff",
                }:
                    raise GovernanceDenied("Python module is not allowlisted")
            else:
                script = Path(argv[1])
                resolved = (
                    script.resolve()
                    if script.is_absolute()
                    else (self.repo_root / script).resolve()
                )
                allowed_scripts = (
                    self.repo_root / "scripts" / "archive",
                    self.repo_root / "scripts" / "ci",
                    self.repo_root / "scripts" / "cognitive",
                )
                if (
                    not any(
                        resolved == root or root in resolved.parents for root in allowed_scripts
                    )
                    or resolved.suffix != ".py"
                ):
                    raise GovernanceDenied(
                        "Python script is outside the allowlisted repository roots"
                    )
        if executable == "git":
            if len(argv) >= 3 and argv[1] == "-C":
                git_subcommand = argv[3] if len(argv) >= 4 else None
            else:
                git_subcommand = argv[1] if len(argv) >= 2 else None
            if git_subcommand not in {
                "status",
                "diff",
                "rev-parse",
                "branch",
                "worktree",
                "apply",
                "add",
                "commit",
                "merge",
                "reset",
                "clean",
                "log",
                "show",
                "ls-files",
            }:
                raise GovernanceDenied(f"git subcommand not allowlisted: {git_subcommand}")
        if executable == "bash":
            if len(argv) != 2:
                raise GovernanceDenied("bash arguments are not allowlisted")
            bash_script = argv[1].replace("\\", "/")
            if bash_script != "scripts/codex_local_gates.sh" and not bash_script.startswith(
                "scripts/ci/"
            ):
                raise GovernanceDenied("bash script is not allowlisted")
        if not self.executor_circuit.can_call():
            raise GovernanceDenied("executor circuit is open")
        return argv

    def validate_diff(self, diff_text: str) -> PatchAttempt:
        """Parse, hash, and hard-bound a candidate unified diff."""

        if not diff_text or not diff_text.strip():
            raise GovernanceDenied("empty candidate diff")
        if re.search(r"^(?:new file mode|old mode|new mode) 120000$", diff_text, re.MULTILINE):
            raise GovernanceDenied("candidate diff creates a symlink")
        changed_files: list[str] = []
        for match in re.finditer(
            r"^(?:---\s+a/(.+)|\+\+\+\s+b/(.+))$",
            diff_text,
            re.MULTILINE,
        ):
            relative = (match.group(1) or match.group(2) or "").strip()
            if relative and relative != "/dev/null":
                changed_files.append(relative)
        if not changed_files:
            raise GovernanceDenied("candidate diff contains no file target")
        changed_files = sorted(set(changed_files))
        if len(changed_files) > self.limits.max_changed_files:
            raise GovernanceDenied("candidate diff exceeds the 20-file limit")

        changed_lines = 0
        for line in diff_text.splitlines():
            if line.startswith(("+++ ", "--- ")):
                continue
            if line.startswith("+") or line.startswith("-"):
                changed_lines += 1
        if changed_lines > self.limits.max_changed_lines:
            raise GovernanceDenied("candidate diff exceeds the 1,000-changed-line limit")

        return PatchAttempt(
            diff_text=diff_text,
            diff_hash=hashlib.sha256(diff_text.encode("utf-8")).hexdigest(),
            changed_files=tuple(changed_files),
            changed_lines=changed_lines,
        )

    def record_patch_attempt(self, diff_text: str) -> PatchAttempt:
        attempt = self.validate_diff(diff_text)
        self.assert_task_within_bounds()
        if attempt.diff_hash in self._seen_patch_hashes:
            return attempt
        self._seen_patch_hashes.add(attempt.diff_hash)
        self.patch_attempts += 1
        if self.patch_attempts > self.limits.max_patch_attempts:
            raise GovernanceDenied("maximum patch-attempt count of 3 exceeded")
        return attempt

    def record_healing_pass(self) -> None:
        self.healing_passes += 1
        if self.healing_passes > self.limits.max_healing_passes:
            raise GovernanceDenied("maximum healing-pass count of 2 exceeded")

    def record_tool_failure(self, *, kind: str = "executor", reason: str = "") -> None:
        self.tool_failures += 1
        if kind == "model":
            self.model_circuit.record_failure()
        else:
            self.executor_circuit.record_failure()
        if self.tool_failures > self.limits.max_tool_failures:
            raise GovernanceDenied(f"tool-failure limit exceeded: {reason}")

    def record_model_success(self) -> None:
        self.model_circuit.record_success()

    def record_executor_success(self) -> None:
        self.executor_circuit.record_success()

    def record_cycle(
        self,
        previous: CycleOutcome,
        current: CycleOutcome,
    ) -> bool:
        """Return True only for a strictly improving G0-G5 cycle."""

        failing_reduced = current.failing_assertions < previous.failing_assertions
        gate_advanced = (
            current.highest_passing_gate > previous.highest_passing_gate
            and not current.failed_previously_passing_gates
        )
        improved = failing_reduced or gate_advanced
        if improved:
            self.consecutive_no_improvement = 0
        else:
            self.consecutive_no_improvement += 1
        self.last_cycle = current
        return improved

    def record_oscillation(self, traceback_signature: str, diff_hash: str) -> bool:
        """Return True when the same traceback/diff pair repeats twice."""

        key = (traceback_signature.strip() or "unknown", diff_hash.strip())
        count = self.oscillation_counts.get(key, 0) + 1
        self.oscillation_counts[key] = count
        return count >= 2

    def assert_mutation_allowed(self, path: str | Path, worktree: str | Path) -> None:
        self.assert_task_within_bounds()
        self.validate_mutation(path, worktree=worktree)

    def summarize(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "profile": self.profile,
            "safe_mode": self.safe_mode,
            "patch_attempts": self.patch_attempts,
            "max_patch_attempts": self.limits.max_patch_attempts,
            "healing_passes": self.healing_passes,
            "max_healing_passes": self.limits.max_healing_passes,
            "tool_failures": self.tool_failures,
            "max_tool_failures": self.limits.max_tool_failures,
            "consecutive_no_improvement": self.consecutive_no_improvement,
            "model_circuit": self.model_circuit.state,
            "executor_circuit": self.executor_circuit.state,
        }
