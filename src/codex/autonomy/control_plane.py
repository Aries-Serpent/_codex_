"""Fail-closed governance control plane for autonomous repository operations."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from enum import Enum
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Sequence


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

    def available(self) -> bool:
        with self._lock:
            state = self._get_state_locked()
            return state == "closed" or (state == "half_open" and not self.half_open_probe_used)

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


class EvidenceState(str, Enum):
    """Fail-closed tri-state for live authorization evidence."""

    PASS = "PASS"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class PublicationPermission:
    """Immutable publication decision for one repository operation."""

    operation: str
    state: EvidenceState
    reason: str
    evidence_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.operation, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", self.operation):
            raise GovernanceDenied("publication operation is not path-safe")
        if not isinstance(self.state, EvidenceState):
            raise GovernanceDenied("publication state must be PASS, BLOCKED, or UNKNOWN")
        if not isinstance(self.reason, str) or not self.reason:
            raise GovernanceDenied("publication decision requires an evidence reason")
        if not re.fullmatch(r"[0-9a-f]{64}", self.evidence_sha256):
            raise GovernanceDenied("publication evidence digest must be SHA-256")

    def to_dict(self) -> dict[str, object]:
        return {
            "operation": self.operation,
            "state": self.state.value,
            "reason": self.reason,
            "evidence_sha256": self.evidence_sha256,
        }


@dataclass(frozen=True, slots=True)
class AuthorizationSnapshot:
    """Runtime-only, exact-SHA evidence used to gate repository publication."""

    repository: str
    branch: str
    head_sha: str
    base_sha: str
    base_branch: str
    observed_at: str
    selected_actor: str
    selected_source: str
    credential_state: EvidenceState
    live_transport: EvidenceState
    operation_permissions: Mapping[str, EvidenceState] = field(default_factory=dict)
    pr_number: int | None = None
    pr_url: str | None = None
    dirty_paths: tuple[str, ...] = ()
    untracked_paths: tuple[str, ...] = ()
    review_sha: str | None = None
    check_sha: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.repository, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository):
            raise GovernanceDenied("authorization repository must be owner/repository")
        if not isinstance(self.branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@{}^~:+-]{0,159}", self.branch):
            raise GovernanceDenied("authorization branch is not a safe Git ref")
        if not re.fullmatch(r"[0-9a-f]{40}", self.head_sha):
            raise GovernanceDenied("authorization head SHA must be an exact 40-character SHA")
        if not re.fullmatch(r"[0-9a-f]{40}", self.base_sha):
            raise GovernanceDenied("authorization base SHA must be an exact 40-character SHA")
        if not isinstance(self.base_branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@{}^~:+-]{0,159}", self.base_branch):
            raise GovernanceDenied("authorization base branch is not a safe Git ref")
        if not isinstance(self.observed_at, str) or not self.observed_at:
            raise GovernanceDenied("authorization snapshot requires an observation timestamp")
        if not isinstance(self.selected_actor, str) or not self.selected_actor:
            raise GovernanceDenied("authorization snapshot requires a selected actor")
        if not isinstance(self.selected_source, str) or not self.selected_source:
            raise GovernanceDenied("authorization snapshot requires a credential source")
        if not isinstance(self.credential_state, EvidenceState):
            raise GovernanceDenied("credential state must be PASS, BLOCKED, or UNKNOWN")
        if not isinstance(self.live_transport, EvidenceState):
            raise GovernanceDenied("live transport state must be PASS, BLOCKED, or UNKNOWN")

        permissions: dict[str, EvidenceState] = {}
        for operation, state in self.operation_permissions.items():
            if not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", operation):
                raise GovernanceDenied("authorization operation is not path-safe")
            if not isinstance(state, EvidenceState):
                raise GovernanceDenied("authorization operation state must be PASS, BLOCKED, or UNKNOWN")
            permissions[operation] = state

        if self.pr_number is not None:
            if isinstance(self.pr_number, bool) or not isinstance(self.pr_number, int) or self.pr_number < 1:
                raise GovernanceDenied("authorization PR number must be positive")
        if self.pr_url is not None:
            if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/[1-9][0-9]*", self.pr_url):
                raise GovernanceDenied("authorization PR URL is not canonical")
        if self.review_sha is not None and not re.fullmatch(r"[0-9a-f]{40}", self.review_sha):
            raise GovernanceDenied("review SHA must be an exact 40-character SHA")
        if self.check_sha is not None and not re.fullmatch(r"[0-9a-f]{40}", self.check_sha):
            raise GovernanceDenied("check SHA must be an exact 40-character SHA")

        object.__setattr__(self, "operation_permissions", dict(sorted(permissions.items())))
        object.__setattr__(self, "dirty_paths", tuple(sorted(set(self.dirty_paths))))
        object.__setattr__(self, "untracked_paths", tuple(sorted(set(self.untracked_paths))))

    def exact_head_matches(self, current_head_sha: str) -> bool:
        """Return True only for an exact, full-SHA match."""

        return bool(re.fullmatch(r"[0-9a-f]{40}", current_head_sha)) and current_head_sha == self.head_sha

    def to_dict(self) -> dict[str, object]:
        return {
            "repository": self.repository,
            "branch": self.branch,
            "head_sha": self.head_sha,
            "base_sha": self.base_sha,
            "base_branch": self.base_branch,
            "observed_at": self.observed_at,
            "selected_actor": self.selected_actor,
            "selected_source": self.selected_source,
            "credential_state": self.credential_state.value,
            "live_transport": self.live_transport.value,
            "operation_permissions": {
                operation: state.value
                for operation, state in sorted(self.operation_permissions.items())
            },
            "pr_number": self.pr_number,
            "pr_url": self.pr_url,
            "dirty_paths": list(self.dirty_paths),
            "untracked_paths": list(self.untracked_paths),
            "review_sha": self.review_sha,
            "check_sha": self.check_sha,
        }

    def digest(self) -> str:
        canonical = json.dumps(
            self.to_dict(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def publication_permission(self, operation: str) -> PublicationPermission:
        """Return a fail-closed decision for one named publication operation."""

        if not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", operation):
            raise GovernanceDenied("publication operation is not path-safe")
        if self.credential_state is not EvidenceState.PASS:
            return PublicationPermission(
                operation,
                EvidenceState.BLOCKED,
                "live credential evidence is not PASS",
                self.digest(),
            )
        if self.live_transport is not EvidenceState.PASS:
            return PublicationPermission(
                operation,
                EvidenceState.BLOCKED,
                "live transport evidence is not PASS",
                self.digest(),
            )
        state = self.operation_permissions.get(operation, EvidenceState.UNKNOWN)
        if state is EvidenceState.PASS:
            reason = "live task-scoped operation evidence is PASS"
        elif state is EvidenceState.BLOCKED:
            reason = "live task-scoped operation evidence is BLOCKED"
        else:
            reason = "live task-scoped operation evidence is UNKNOWN"
        return PublicationPermission(operation, state, reason, self.digest())


@dataclass(frozen=True, slots=True)
class ExactShaBinding:
    """Immutable identity reconciliation for one PR/delivery candidate."""

    repository: str
    base_branch: str
    base_sha: str
    head_sha: str
    worktree_sha: str
    candidate_sha: str
    diff_hash: str
    pr_number: int | None = None
    issue_number: int | None = None
    review_sha: str | None = None
    check_sha: str | None = None
    closeout_sha: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.repository, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository):
            raise GovernanceDenied("delivery repository must be owner/repository")
        if not isinstance(self.base_branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@{}^~:+-]{0,159}", self.base_branch):
            raise GovernanceDenied("delivery base branch is not a safe Git ref")
        for field_name in ("base_sha", "head_sha", "worktree_sha", "candidate_sha"):
            value = getattr(self, field_name)
            if not re.fullmatch(r"[0-9a-f]{40}", value):
                raise GovernanceDenied(f"delivery {field_name} must be an exact 40-character SHA")
        if not re.fullmatch(r"[0-9a-f]{64}", self.diff_hash):
            raise GovernanceDenied("delivery diff hash must be SHA-256")
        for field_name, value in (("pr_number", self.pr_number), ("issue_number", self.issue_number)):
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                    raise GovernanceDenied(f"delivery {field_name} must be positive")
        for field_name in ("review_sha", "check_sha", "closeout_sha"):
            value = getattr(self, field_name)
            if value is not None:
                if not re.fullmatch(r"[0-9a-f]{40}", value):
                    raise GovernanceDenied(f"delivery {field_name} must be an exact 40-character SHA")
        if self.worktree_sha != self.head_sha:
            raise GovernanceDenied("worktree SHA differs from the reviewed head SHA")
        if self.candidate_sha != self.head_sha:
            raise GovernanceDenied("candidate SHA differs from the reviewed head SHA")
        for field_name in ("review_sha", "check_sha", "closeout_sha"):
            value = getattr(self, field_name)
            if value is not None and value != self.head_sha:
                raise GovernanceDenied(f"delivery {field_name} differs from the reviewed head SHA")

    def reconciliation_error(
        self,
        *,
        current_base_sha: str | None = None,
        current_head_sha: str | None = None,
        current_worktree_sha: str | None = None,
        current_candidate_sha: str | None = None,
        current_review_sha: str | None = None,
        current_check_sha: str | None = None,
        current_closeout_sha: str | None = None,
    ) -> str | None:
        """Return the first exact identity mismatch, or None if identities agree."""

        checks = (
            ("base SHA", current_base_sha, self.base_sha),
            ("head SHA", current_head_sha, self.head_sha),
            ("worktree SHA", current_worktree_sha, self.worktree_sha),
            ("candidate SHA", current_candidate_sha, self.candidate_sha),
            ("review SHA", current_review_sha, self.review_sha),
            ("check SHA", current_check_sha, self.check_sha),
            ("closeout SHA", current_closeout_sha, self.closeout_sha),
        )
        for identity_name, current, bound in checks:
            if current is not None:
                if not re.fullmatch(r"[0-9a-f]{40}", current):
                    return f"current {identity_name} is not an exact 40-character SHA"
                if current != bound:
                    return f"current {identity_name} differs from the bound {identity_name}"
        return None

    def reconcile(
        self,
        *,
        current_base_sha: str | None = None,
        current_head_sha: str | None = None,
        current_worktree_sha: str | None = None,
        current_candidate_sha: str | None = None,
        current_review_sha: str | None = None,
        current_check_sha: str | None = None,
        current_closeout_sha: str | None = None,
    ) -> bool:
        return self.reconciliation_error(
            current_base_sha=current_base_sha,
            current_head_sha=current_head_sha,
            current_worktree_sha=current_worktree_sha,
            current_candidate_sha=current_candidate_sha,
            current_review_sha=current_review_sha,
            current_check_sha=current_check_sha,
            current_closeout_sha=current_closeout_sha,
        ) is None

    def exact_head_matches(self, current_head_sha: str) -> bool:
        return bool(re.fullmatch(r"[0-9a-f]{40}", current_head_sha)) and current_head_sha == self.head_sha

    def to_dict(self) -> dict[str, object]:
        return {
            "repository": self.repository,
            "base_branch": self.base_branch,
            "base_sha": self.base_sha,
            "head_sha": self.head_sha,
            "worktree_sha": self.worktree_sha,
            "candidate_sha": self.candidate_sha,
            "diff_hash": self.diff_hash,
            "pr_number": self.pr_number,
            "issue_number": self.issue_number,
            "review_sha": self.review_sha,
            "check_sha": self.check_sha,
            "closeout_sha": self.closeout_sha,
        }

    def digest(self) -> str:
        canonical = json.dumps(
            self.to_dict(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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
_GIT_REVISION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/@{}^~:+-]{0,159}")
_TRUSTED_SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
CREDENTIAL_ENV_NAMES = (
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "CODEX_MASTER_KEY",
    "CODEX_BACKUP_KEY",
    "CODEX_SCOPED_PAT",
    "COPILOT_GITHUB_TOKEN",
    "COPILOT_AGENT_TOKEN",
    "GITHUB_APP_TOKEN",
    "GITHUB_APP_PRIVATE_KEY",
    "GITHUB_APP_ID",
    "ACTIONS_ID_TOKEN_REQUEST_URL",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
    "OPENAI_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "SPARK_API_KEY",
    "ANTHROPIC_API_KEY",
    "HF_TOKEN",
    "HUGGING_FACE_HUB_TOKEN",
    "PYPI_API_TOKEN",
    "NPM_TOKEN",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_PROFILE",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "AZURE_CLIENT_SECRET",
    "AZURE_CLIENT_ID",
    "AZURE_TENANT_ID",
    "SSH_AUTH_SOCK",
)


def normalized_absolute_path(value: str | Path, *, base: Path | None = None) -> Path:
    path = Path(value)
    if not path.is_absolute() and base is not None:
        path = base / path
    return Path(os.path.abspath(os.fspath(path)))


def scrub_subprocess_environment(
    environ: Mapping[str, str] | None = None,
    *,
    import_root: str | Path | None = None,
) -> dict[str, str]:
    """Return a child environment without hosted or cloud credentials."""

    environment = dict(os.environ if environ is None else environ)
    for name in CREDENTIAL_ENV_NAMES:
        environment.pop(name, None)
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_INDEX_FILE",
        "GIT_CEILING_DIRECTORIES",
        "GIT_DISCOVERY_ACROSS_FILESYSTEM",
        "GIT_CONFIG_PARAMETERS",
        "GIT_EXTERNAL_DIFF",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "PYTHONPATH",
        "PYTHONHOME",
        "LD_PRELOAD",
        "LD_AUDIT",
        "LD_LIBRARY_PATH",
        "LD_PROFILE",
        "LD_PROFILE_OUTPUT",
        "DYLD_INSERT_LIBRARIES",
        "DYLD_LIBRARY_PATH",
        "DYLD_FRAMEWORK_PATH",
        "BASH_ENV",
        "ENV",
        "SHELLOPTS",
        "BASHOPTS",
        "PROMPT_COMMAND",
        "CDPATH",
        "GIT_EXEC_PATH",
        "PYTHONSTARTUP",
        "PYTHONINSPECT",
        "PYTHONBREAKPOINT",
        "NODE_OPTIONS",
        "RUBYOPT",
        "PERL5OPT",
    ):
        environment.pop(name, None)
    for name in tuple(environment):
        if name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_", "BASH_FUNC_")):
            environment.pop(name, None)
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_COUNT"] = "2"
    environment["GIT_CONFIG_KEY_0"] = "core.hooksPath"
    environment["GIT_CONFIG_VALUE_0"] = os.devnull
    environment["GIT_CONFIG_KEY_1"] = "core.fsmonitor"
    environment["GIT_CONFIG_VALUE_1"] = "false"
    environment["GIT_PAGER"] = "cat"
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["PATH"] = _TRUSTED_SYSTEM_PATH
    if import_root is not None:
        root = Path(import_root).resolve(strict=False)
        source_root = root / "src"
        environment["PYTHONPATH"] = str(source_root if source_root.is_dir() else root)
    return environment


def validate_git_revision(value: str) -> str:
    """Reject option-like or malformed Git revision input."""

    revision = str(value).strip()
    if not revision or _GIT_REVISION_RE.fullmatch(revision) is None:
        raise GovernanceDenied("Git revision is not a safe repository reference")
    return revision


def validate_task_id(task_id: str) -> str:
    """Return a bounded task ID that cannot escape runtime directories."""

    if not isinstance(task_id, str) or _TASK_ID_RE.fullmatch(task_id) is None:
        raise GovernanceDenied("task ID must be 1-128 path-safe ASCII characters")
    return task_id


def _validate_git_directory(
    control_plane: "GovernanceControlPlane",
    value: str,
    *,
    for_cleanup: bool = False,
) -> Path:
    target = Path(value)
    if not target.is_absolute():
        raise GovernanceDenied("git -C target must be absolute")
    if ".." in target.parts:
        raise GovernanceDenied("git -C target must not contain traversal components")
    current = Path(target.anchor)
    for part in target.parts[1:]:
        current /= part
        if current.is_symlink():
            raise GovernanceDenied("git -C target must not contain symlinks")
    target = normalized_absolute_path(target)
    managed_root = normalized_absolute_path(control_plane.repo_root / ".codex" / "worktrees")
    if target != control_plane.repo_root and (
        target == managed_root or managed_root not in target.parents
    ):
        raise GovernanceDenied("git -C target is outside the repository worktree roots")
    for path in (target, *target.parents):
        if path == control_plane.repo_root.parent:
            break
        if path.is_symlink():
            raise GovernanceDenied("git -C target must not contain symlinks")
    if target != control_plane.repo_root:
        control_plane.validate_managed_worktree(target, for_cleanup=for_cleanup)
    return target


def _control_config_path(repo_root: Path) -> Path | None:
    codex_dir = repo_root / ".codex"
    config_path = codex_dir / "config.toml"
    for component in (codex_dir, config_path):
        if component.is_symlink():
            raise GovernanceDenied("control config path must not contain symlinks")
    if not codex_dir.exists():
        return None
    if not codex_dir.is_dir():
        raise GovernanceDenied("control config directory is invalid")
    if not config_path.exists():
        return None
    if not config_path.is_file():
        raise GovernanceDenied("control config path is not a regular file")
    return config_path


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

        try:
            config_path = _control_config_path(self.repo_root)
        except GovernanceDenied:
            self._governance_config_valid = False
            return defaults
        if config_path is None:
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
            model_failure_threshold=bounded_int(
                "model_circuit_failures",
                defaults.model_failure_threshold,
                100,
            ),
            model_recovery_seconds=bounded_int(
                "model_circuit_recovery_seconds",
                defaults.model_recovery_seconds,
                24 * 60 * 60,
            ),
            executor_failure_threshold=bounded_int(
                "executor_circuit_failures",
                defaults.executor_failure_threshold,
                100,
            ),
            executor_recovery_seconds=bounded_int(
                "executor_circuit_recovery_seconds",
                defaults.executor_recovery_seconds,
                24 * 60 * 60,
            ),
        )

    def _load_safe_mode(self) -> bool:
        try:
            config_path = _control_config_path(self.repo_root)
        except GovernanceDenied:
            return False
        if config_path is not None:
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
        return config_path is None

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
        if not self.executor_circuit.available():
            raise GovernanceDenied(f"executor circuit '{self.executor_circuit.name}' is open")
        if self.profile == "offline-workstation" and not self.model_circuit.available():
            raise GovernanceDenied(f"model circuit '{self.model_circuit.name}' is open")

    def validate_mutation(self, path: str | Path, *, worktree: str | Path | None = None) -> str:
        raw = str(path)
        if any(ord(character) < 32 for character in raw):
            raise GovernanceDenied("control characters are prohibited in repository paths")
        if os.sep != "/":
            raw = raw.replace("\\", "/")
        candidate = Path(raw)
        if worktree is not None:
            worktree_root = Path(worktree).resolve()
            if not candidate.is_absolute():
                lexical = worktree_root / candidate
            else:
                lexical = candidate
        else:
            lexical = candidate if candidate.is_absolute() else (self.repo_root / candidate)
        lexical = normalized_absolute_path(lexical)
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

    def validate_managed_worktree_root(self) -> Path:
        root = normalized_absolute_path(self.repo_root / ".codex" / "worktrees")
        for path in (root, root.parent):
            if path.is_symlink():
                raise GovernanceDenied("managed worktree root must not contain symlinks")
        return root

    def validate_managed_worktree(
        self,
        value: str | Path,
        *,
        for_cleanup: bool = False,
    ) -> Path:
        root = self.validate_managed_worktree_root()
        target = normalized_absolute_path(value, base=self.repo_root)
        if target == root or root not in target.parents:
            raise GovernanceDenied("worktree is outside the managed task root")
        for path in (target, *target.parents):
            if path == root:
                break
            if path.is_symlink():
                raise GovernanceDenied("managed worktree must not contain symlinks")
        if not target.is_dir():
            raise GovernanceDenied("managed worktree does not exist")
        if not for_cleanup:
            self.authorize_executor_call()
        try:
            result = subprocess.run(
                ("git", "worktree", "list", "--porcelain", "-z"),
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env=scrub_subprocess_environment(),
            )
        except subprocess.TimeoutExpired as exc:
            if not for_cleanup:
                self.record_tool_failure(kind="executor", reason="worktree registration timeout")
            raise GovernanceDenied("Git worktree registration check timed out") from exc
        if result.returncode != 0:
            if not for_cleanup:
                self.record_tool_failure(kind="executor", reason=result.stderr)
            raise GovernanceDenied("cannot enumerate registered Git worktrees")
        if not for_cleanup:
            self.record_executor_success()
        registered = {
            normalized_absolute_path(record.removeprefix("worktree "))
            for record in result.stdout.split("\0")
            if record.startswith("worktree ")
        }
        if target not in registered:
            raise GovernanceDenied("worktree is not registered with the active repository")
        return target

    def validate_subprocess(
        self,
        command: Sequence[str],
        *,
        for_cleanup: bool = False,
        import_root: str | Path | None = None,
    ) -> tuple[str, ...]:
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
        if executable in {"python", "python3", "pytest", "ruff", "pre-commit", "nox"}:
            if executable in {"python", "python3"}:
                if len(argv) >= 3 and argv[1] == "-m":
                    argv = (sys.executable, "-P", *argv[1:])
                else:
                    argv = (sys.executable, "-I", *argv[1:])
            else:
                module_name = "pre_commit" if executable == "pre-commit" else executable
                argv = (sys.executable, "-P", "-m", module_name, *argv[1:])
        else:
            trusted = shutil.which(executable, path=_TRUSTED_SYSTEM_PATH)
            if trusted is None:
                raise GovernanceDenied(f"trusted system executable is unavailable: {executable}")
            resolved_trusted = Path(trusted).resolve()
            trusted_roots = tuple(Path(root).resolve() for root in _TRUSTED_SYSTEM_PATH.split(":"))
            if not any(
                resolved_trusted == root or root in resolved_trusted.parents
                for root in trusted_roots
            ):
                raise GovernanceDenied(f"trusted system executable escaped its root: {executable}")
            argv = (str(resolved_trusted), *argv[1:])
        if executable in {"python", "python3"}:
            if len(argv) < 3:
                raise GovernanceDenied("Python requires an explicit module or repository script")
            if argv[2] in {"-c", "-"}:
                raise GovernanceDenied("Python inline code is not allowlisted")
            if argv[2] == "-m":
                if len(argv) < 4 or argv[3] not in {
                    "codex.autonomy.cli",
                    "compileall",
                    "py_compile",
                    "pytest",
                    "ruff",
                }:
                    raise GovernanceDenied("Python module is not allowlisted")
                module_root = (
                    normalized_absolute_path(import_root, base=self.repo_root)
                    if import_root is not None
                    else self.repo_root
                )
                for argument in argv[4:]:
                    if argument.startswith("-"):
                        continue
                    if argv[3] == "ruff" and argument in {"check", "format"}:
                        continue
                    candidate_text = argument.split("::", 1)[0]
                    candidate = normalized_absolute_path(candidate_text, base=module_root)
                    if candidate != module_root and module_root not in candidate.parents:
                        raise GovernanceDenied(
                            "Python module argument escapes the repository worktree"
                        )
                    for path in (candidate, *candidate.parents):
                        if path == module_root:
                            break
                        if path.is_symlink():
                            raise GovernanceDenied("Python module argument contains a symlink")
            else:
                script = Path(argv[2])
                script_root = (
                    normalized_absolute_path(import_root, base=self.repo_root)
                    if import_root is not None
                    else self.repo_root
                )
                resolved = normalized_absolute_path(script, base=script_root)
                for path in (resolved, *resolved.parents):
                    if path == script_root:
                        break
                    if path.is_symlink():
                        raise GovernanceDenied("Python script must not contain symlinks")
                allowed_scripts = (
                    script_root / "scripts" / "archive",
                    script_root / "scripts" / "ci",
                    script_root / "scripts" / "cognitive",
                )
                if (
                    not any(
                        resolved == root or root in resolved.parents for root in allowed_scripts
                    )
                    or resolved.suffix != ".py"
                    or not resolved.is_file()
                ):
                    raise GovernanceDenied(
                        "Python script is outside the allowlisted repository roots"
                    )
                argv = (argv[0], argv[1], str(resolved), *argv[3:])
        if executable == "git":
            if len(argv) >= 3 and argv[1] == "-C":
                git_directory = _validate_git_directory(
                    self,
                    argv[2],
                    for_cleanup=for_cleanup,
                )
                argv = (argv[0], argv[1], str(git_directory), *argv[3:])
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
                "ls-tree",
                "config",
                "update-ref",
                "read-tree",
                "symbolic-ref",
            }:
                raise GovernanceDenied(f"git subcommand not allowlisted: {git_subcommand}")
        if executable == "bash":
            script = normalized_absolute_path(self.repo_root / "scripts" / "codex_local_gates.sh")
            if len(argv) != 2 or argv[1] != "scripts/codex_local_gates.sh":
                raise GovernanceDenied("bash script is not allowlisted")
            if any(path.is_symlink() for path in (script, script.parent, script.parent.parent)):
                raise GovernanceDenied("bash script must not contain symlinks")
            if not script.is_file():
                raise GovernanceDenied("bash script is not present")
            argv = (argv[0], str(script))
        return argv

    def authorize_executor_call(self) -> None:
        if not self.executor_circuit.can_call():
            raise GovernanceDenied("executor circuit is open")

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
            if "\t" in relative:
                relative = relative.split("\t", 1)[0]
            if relative.startswith('"') or "\\" in relative:
                raise GovernanceDenied("quoted or escaped diff paths are not supported")
            if relative and relative != "/dev/null":
                changed_files.append(relative)
        if not changed_files:
            raise GovernanceDenied("candidate diff contains no file target")
        changed_files = sorted(set(changed_files))
        if len(changed_files) > self.limits.max_changed_files:
            raise GovernanceDenied("candidate diff exceeds the 20-file limit")

        changed_lines = 0
        in_hunk = False
        for line in diff_text.splitlines():
            if line.startswith("diff --git "):
                in_hunk = False
            elif line.startswith("@@"):
                in_hunk = True
            elif in_hunk and line.startswith("+"):
                changed_lines += 1
            elif in_hunk and line.startswith("-"):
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
