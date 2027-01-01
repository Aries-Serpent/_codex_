"""Typed deterministic G0-G5 verification gate chain."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from .control_plane import (
    ExactShaBinding,
    GovernanceControlPlane,
    GovernanceDenied,
    scrub_subprocess_environment,
    validate_git_revision,
    validate_task_id,
)
from .learning import record_verification_episode
from .planning import route_files
from .state_db import UnifiedStateDB
from .worktree import WorktreeManager
from .verification.resources import ResourceGuard


@dataclass(frozen=True, slots=True)
class GateResult:
    gate: str
    passed: bool
    exit_code: int
    evidence_path: Path | None
    changed_files: tuple[str, ...]
    output_hash: str
    started_at: str
    finished_at: str
    detail: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "gate": self.gate,
            "passed": self.passed,
            "exit_code": self.exit_code,
            "evidence_path": str(self.evidence_path) if self.evidence_path else None,
            "changed_files": list(self.changed_files),
            "output_hash": self.output_hash,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "detail": self.detail,
        }


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class GateRunner:
    """Run G0 through G5 sequentially and persist immutable JSON evidence."""

    GATES = ("G0", "G1", "G2", "G3", "G4", "G5")

    def __init__(
        self,
        repo_root: str | Path,
        *,
        profile: str = "codespace",
        task_id: str | None = None,
        base_sha: str | None = None,
        head_sha: str | None = None,
        worktree: str | Path | None = None,
        commit_sha: str | None = None,
        db_path: str | Path | None = None,
        control_plane: GovernanceControlPlane | None = None,
        worktree_manager: "WorktreeManager | None" = None,
        expected_ref: str | None = None,
        full_suite: bool = False,
        exact_binding: ExactShaBinding | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.profile = profile
        self.resource_guard = ResourceGuard(self.repo_root)
        self.full_suite = full_suite
        self.task_id = validate_task_id(task_id or f"verify-{uuid.uuid4().hex[:12]}")
        self.base_sha = validate_git_revision(base_sha) if base_sha else None
        self.head_sha = validate_git_revision(head_sha or "HEAD")
        self.commit_sha = validate_git_revision(commit_sha) if commit_sha else None
        self.expected_ref = validate_git_revision(expected_ref) if expected_ref else None
        self.exact_binding = exact_binding
        self.control_plane = control_plane or GovernanceControlPlane(
            self.repo_root,
            profile=profile,
            task_id=self.task_id,
        )
        self.worktree_manager = worktree_manager
        self.worktree = (
            self.control_plane.validate_managed_worktree(worktree) if worktree is not None else None
        )
        self.db = UnifiedStateDB(self.repo_root, db_path)
        self.results: list[GateResult] = []
        self.changed_files_error: str | None = None
        self.changed_line_count = 0
        self.changed_files = self._changed_files()
        self._learning_recorded = False

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "GateRunner":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _offline_env(self, import_root: Path | None = None) -> dict[str, str]:
        env = scrub_subprocess_environment(import_root=import_root)
        env.update(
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
                "GOMAXPROCS": "1",
                "MAKEFLAGS": "-j1",
                "NODE_OPTIONS": "--max-old-space-size=512",
                "CODEX_PYTEST_WORKERS": "1",
            }
        )
        if self.profile == "offline-workstation":
            env.update(
                {
                    "HF_HUB_OFFLINE": "1",
                    "TRANSFORMERS_OFFLINE": "1",
                    "HF_DATASETS_OFFLINE": "1",
                    "HF_HUB_DISABLE_TELEMETRY": "1",
                    "NO_PROXY": "*",
                    "no_proxy": "*",
                    "HTTP_PROXY": "",
                    "HTTPS_PROXY": "",
                    "ALL_PROXY": "",
                }
            )
        return env

    def _run_git_enumeration(
        self,
        command: tuple[str, ...],
        *,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        argv = self.control_plane.validate_subprocess(command)
        run_cwd = Path(cwd or self.repo_root).resolve()
        if run_cwd != self.repo_root:
            run_cwd = self.control_plane.validate_managed_worktree(run_cwd)
        self.control_plane.authorize_executor_call()
        try:
            result = subprocess.run(
                argv,
                cwd=run_cwd,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
                env=self._offline_env(),
            )
        except subprocess.TimeoutExpired:
            self.control_plane.record_tool_failure(kind="executor", reason="git timeout")
            raise
        if result.returncode == 0:
            self.control_plane.record_executor_success()
        else:
            self.control_plane.record_tool_failure(kind="executor", reason=result.stderr[:500])
        return result

    def _changed_files(self) -> tuple[str, ...]:
        if self.commit_sha is not None and self.base_sha is None:
            self.changed_files_error = "integration commit requires an exact base revision"
            return ()
        revisions = (self.base_sha, self.head_sha) if self.base_sha else (self.head_sha,)
        resolved_revisions: dict[str, str] = {}
        for revision in revisions:
            try:
                resolved = self._run_git_enumeration(
                    (
                        "git",
                        "rev-parse",
                        "--verify",
                        "--end-of-options",
                        f"{revision}^{{commit}}",
                    )
                )
            except (GovernanceDenied, subprocess.TimeoutExpired) as exc:
                self.changed_files_error = f"invalid base/head revision: {revision}: {exc}"
                return ()
            if resolved.returncode != 0:
                self.changed_files_error = f"invalid base/head revision: {revision}"
                return ()
            resolved_revisions[revision] = resolved.stdout.strip()
        if self.exact_binding is not None:
            reviewed_head = resolved_revisions.get(self.head_sha)
            current_base = resolved_revisions.get(self.base_sha) if self.base_sha else None
            binding_error = self.exact_binding.reconciliation_error(
                current_base_sha=current_base,
                current_head_sha=reviewed_head,
            )
            if binding_error is not None:
                self.changed_files_error = binding_error
                return ()
        if self.commit_sha is not None:
            if self.worktree is None:
                self.changed_files_error = "integration commit requires a managed worktree"
                return ()
            try:
                commit_result = self._run_git_enumeration(
                    (
                        "git",
                        "rev-parse",
                        "--verify",
                        "--end-of-options",
                        f"{self.commit_sha}^{{commit}}",
                    )
                )
                worktree_result = self._run_git_enumeration(
                    ("git", "-C", str(self.worktree), "rev-parse", "HEAD"),
                    cwd=self.worktree,
                )
            except (GovernanceDenied, subprocess.TimeoutExpired) as exc:
                self.changed_files_error = f"could not bind integration head: {exc}"
                return ()
            reviewed_head = resolved_revisions.get(self.head_sha)
            if (
                commit_result.returncode != 0
                or worktree_result.returncode != 0
                or reviewed_head != commit_result.stdout.strip()
                or reviewed_head != worktree_result.stdout.strip()
            ):
                self.changed_files_error = (
                    "reviewed head, managed worktree HEAD, and integration commit differ"
                )
                return ()
            if self.exact_binding is not None:
                binding_error = self.exact_binding.reconciliation_error(
                    current_base_sha=resolved_revisions.get(self.base_sha) if self.base_sha else None,
                    current_head_sha=reviewed_head,
                    current_worktree_sha=worktree_result.stdout.strip(),
                    current_candidate_sha=commit_result.stdout.strip(),
                )
                if binding_error is not None:
                    self.changed_files_error = binding_error
                    return ()
        if self.base_sha:
            command: tuple[str, ...] = (
                "git",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--name-only",
                "-z",
                self.base_sha,
                self.head_sha,
            )
        else:
            command = (
                "git",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--name-only",
                "-z",
                self.head_sha,
            )
        try:
            result = self._run_git_enumeration(
                command,
                cwd=self.worktree or self.repo_root,
            )
        except (GovernanceDenied, subprocess.TimeoutExpired) as exc:
            self.changed_files_error = f"could not enumerate changed files: {exc}"
            return ()
        if result.returncode != 0:
            self.changed_files_error = "git diff could not enumerate changed files"
            return ()
        staged = self._run_git_enumeration(
            (
                "git",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--cached",
                "--name-only",
                "-z",
                "HEAD",
            ),
            cwd=self.worktree or self.repo_root,
        )
        values = {
            value if os.sep == "/" else value.replace("\\", "/")
            for value in result.stdout.split("\0")
            if value
        }
        if self.base_sha:
            unstaged = self._run_git_enumeration(
                (
                    "git",
                    "diff",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--name-only",
                    "-z",
                    "HEAD",
                ),
                cwd=self.worktree or self.repo_root,
            )
            if unstaged.returncode != 0:
                self.changed_files_error = "git diff could not enumerate unstaged files"
                return ()
            values.update(
                value if os.sep == "/" else value.replace("\\", "/")
                for value in unstaged.stdout.split("\0")
                if value
            )
        if staged.returncode != 0:
            self.changed_files_error = "git diff could not enumerate staged files"
            return ()
        values.update(
            value if os.sep == "/" else value.replace("\\", "/")
            for value in staged.stdout.split("\0")
            if value
        )
        untracked = self._run_git_enumeration(
            ("git", "ls-files", "-z", "--others", "--exclude-standard"),
            cwd=self.worktree or self.repo_root,
        )
        if untracked.returncode != 0:
            self.changed_files_error = "git ls-files could not enumerate untracked files"
            return ()
        untracked_values = {
            value if os.sep == "/" else value.replace("\\", "/")
            for value in untracked.stdout.split("\0")
            if value
        }
        values.update(untracked_values)

        numstat_options = ("--no-ext-diff", "--no-textconv", "--numstat")
        if self.base_sha:
            numstat_commands = [
                ("git", "diff", *numstat_options, self.base_sha, self.head_sha),
                ("git", "diff", *numstat_options, "--cached", "HEAD"),
                ("git", "diff", *numstat_options, "HEAD"),
            ]
        else:
            numstat_commands = [("git", "diff", *numstat_options, self.head_sha)]
        changed_line_count = 0
        for numstat_command in numstat_commands:
            numstat = self._run_git_enumeration(
                numstat_command,
                cwd=self.worktree or self.repo_root,
            )
            if numstat.returncode != 0:
                self.changed_files_error = "git diff could not enumerate changed lines"
                return ()
            for line in numstat.stdout.splitlines():
                fields = line.split("\t", 2)
                if len(fields) >= 2:
                    for value in fields[:2]:
                        if value.isdigit():
                            changed_line_count += int(value)
        root = self.worktree or self.repo_root
        for relative in values:
            path = root / relative
            if relative in untracked_values:
                if path.is_file() and not path.is_symlink():
                    try:
                        changed_line_count += len(
                            path.read_text(encoding="utf-8", errors="replace").splitlines()
                        )
                    except OSError:
                        # Unreadable untracked files are intentionally ignored in the line estimate.
                        pass
        self.changed_line_count = changed_line_count
        return tuple(sorted(values))

    def _run_command(
        self,
        gate: str,
        command: Sequence[str],
        *,
        cwd: Path | None = None,
        timeout: int = 300,
    ) -> tuple[int, str]:
        try:
            self.resource_guard.require()
        except GovernanceDenied as exc:
            return 31, f"resource budget preflight failed: {exc}"
        try:
            run_cwd = Path(cwd or self.repo_root).resolve()
            argv = self.control_plane.validate_subprocess(
                tuple(command),
                import_root=run_cwd,
            )
            if run_cwd != self.repo_root:
                run_cwd = self.control_plane.validate_managed_worktree(run_cwd)
            self.control_plane.authorize_executor_call()
        except GovernanceDenied as exc:
            return 10, str(exc)
        try:
            result = subprocess.run(
                argv,
                cwd=run_cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=self._offline_env(import_root=run_cwd),
            )
            output = (result.stdout or "") + (result.stderr or "")
            if result.returncode != 0:
                self.control_plane.record_tool_failure(
                    kind="executor",
                    reason=output[:500],
                )
            else:
                self.control_plane.record_executor_success()
            return result.returncode, output.strip()
        except subprocess.TimeoutExpired as exc:
            self.control_plane.record_tool_failure(
                kind="executor",
                reason=f"{gate} timeout",
            )
            return 124, str(exc)

    def _write_evidence(
        self,
        gate: str,
        passed: bool,
        exit_code: int,
        output: str,
        detail: str,
        started_at: str,
        finished_at: str,
    ) -> Path:
        evidence_dir = self.repo_root / ".codex" / "runs" / self.task_id
        evidence_path = evidence_dir / f"{gate}.json"
        self.control_plane.validate_mutation(evidence_path)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": "codex-gate-evidence/v1",
            "task_id": self.task_id,
            "profile": self.profile,
            "gate": gate,
            "passed": passed,
            "exit_code": exit_code,
            "started_at": started_at,
            "finished_at": finished_at,
            "changed_files": list(self.changed_files),
            "output_sha256": hashlib.sha256(output.encode("utf-8")).hexdigest(),
            "detail": detail,
        }
        temporary = evidence_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, evidence_path)
        try:
            evidence_path.chmod(0o444)
        except OSError:
            # Evidence remains usable when the read-only permission adjustment is unavailable.
            pass
        return evidence_path

    def _record_gate(
        self,
        gate: str,
        passed: bool,
        exit_code: int,
        output: str,
        detail: str,
        started_at: str,
    ) -> GateResult:
        finished_at = _utcnow()
        evidence_error: str | None = None
        try:
            evidence_path = self._write_evidence(
                gate,
                passed,
                exit_code,
                output,
                detail,
                started_at,
                finished_at,
            )
        except (OSError, sqlite3.Error) as exc:
            evidence_path = None
            evidence_error = f"gate evidence persistence failed: {type(exc).__name__}"
            passed = False
            exit_code = 31
            detail = f"{detail}; {evidence_error}"
        try:
            resource_report = self.resource_guard.require()
            if resource_report.warnings:
                output = "\n".join((output, *resource_report.warnings))
        except GovernanceDenied as exc:
            passed = False
            exit_code = 31
            detail = f"{detail}; resource budget failed: {exc}"
            output = "\n".join((output, f"resource budget failed: {exc}"))
        output_hash = hashlib.sha256(output.encode("utf-8")).hexdigest()
        result = GateResult(
            gate=gate,
            passed=passed,
            exit_code=exit_code,
            evidence_path=evidence_path,
            changed_files=self.changed_files,
            output_hash=output_hash,
            started_at=started_at,
            finished_at=finished_at,
            detail=detail,
        )
        self.results.append(result)
        try:
            self.db.record_run(
                run_id=f"{self.task_id}:{gate}",
                task_id=self.task_id,
                gate=gate,
                passed=passed,
                exit_code=exit_code,
                evidence_path=str(evidence_path) if evidence_path is not None else None,
                changed_files=self.changed_files,
                hashes={"output_sha256": output_hash},
                started_at=started_at,
                finished_at=finished_at,
            )
        except sqlite3.Error as exc:
            evidence_error = f"gate SQLite evidence failed: {type(exc).__name__}"
            detail = f"{detail}; {evidence_error}"
            result = GateResult(
                gate=result.gate,
                passed=False,
                exit_code=31,
                evidence_path=result.evidence_path,
                changed_files=result.changed_files,
                output_hash=result.output_hash,
                started_at=result.started_at,
                finished_at=result.finished_at,
                detail=detail,
            )
            self.results[-1] = result
        return result

    def g0_policy(self) -> GateResult:
        started = _utcnow()
        try:
            self.control_plane.assert_task_within_bounds()
            if self.changed_files_error:
                raise GovernanceDenied(self.changed_files_error)
            if len(self.changed_files) > self.control_plane.limits.max_changed_files:
                raise GovernanceDenied(
                    f"changed-file limit exceeded: {len(self.changed_files)} "
                    f"> {self.control_plane.limits.max_changed_files}"
                )
            if self.changed_line_count > self.control_plane.limits.max_changed_lines:
                raise GovernanceDenied(
                    f"changed-line limit exceeded: {self.changed_line_count} "
                    f"> {self.control_plane.limits.max_changed_lines}"
                )
            if self.changed_files:
                self.control_plane.validate_diff(
                    "".join(f"+++ b/{path}\n" for path in self.changed_files)
                )
            for path in self.changed_files:
                self.control_plane.validate_mutation(
                    path,
                    worktree=self.worktree if self.worktree is not None else None,
                )
            output = "G0 policy allowlist and executable hard bounds passed"
            return self._record_gate("G0", True, 0, output, output, started)
        except GovernanceDenied as exc:
            output = str(exc)
            return self._record_gate("G0", False, 10, output, output, started)

    def g1_parse_format(self) -> GateResult:
        started = _utcnow()
        py_files = [path for path in self.changed_files if path.endswith(".py")]
        code = 0
        output_parts: list[str] = []
        if py_files:
            code, output = self._run_command(
                "G1",
                ("python", "-m", "compileall", "-q", *py_files),
                cwd=self.worktree or self.repo_root,
            )
            output_parts.append(output)
        if py_files and importlib.util.find_spec("ruff") is not None:
            ruff_code, ruff_output = self._run_command(
                "G1",
                ("python", "-m", "ruff", "check", *py_files),
                cwd=self.worktree or self.repo_root,
            )
            code = ruff_code if ruff_code != 0 else code
            output_parts.append(ruff_output)
        elif py_files:
            code = 1
            output_parts.append("Ruff is required for G1 parse/format verification")
        output = "\n".join(output_parts) or "G1 parse/format passed"
        return self._record_gate(
            "G1",
            code == 0,
            code,
            output,
            "compileall and changed-Python Ruff verification",
            started,
        )

    def g2_targeted(self) -> GateResult:
        started = _utcnow()
        route_root = self.worktree or self.repo_root
        report = route_files(self.changed_files)
        candidates = report.get("primary_tests", ())
        if not isinstance(candidates, (list, tuple)):
            candidates = ()
        existing = sorted(
            {
                candidate
                for candidate in candidates
                if isinstance(candidate, str) and (route_root / candidate).exists()
            }
        )
        if not existing:
            output = "G2 targeted test routing found no existing test module"
            return self._record_gate("G2", False, 10, output, output, started)
        code, output = self._run_command(
            "G2",
            ("python", "-m", "pytest", "-q", *existing),
            cwd=route_root,
        )
        return self._record_gate(
            "G2",
            code == 0,
            code,
            output,
            (
                "changed-file-first pytest routing"
                if code == 0
                else f"changed-file-first pytest failed: {output[:500]}"
            ),
            started,
        )

    def g3_full(self) -> GateResult:
        started = _utcnow()
        if self.full_suite:
            code, output = self._run_command(
                "G3",
                ("python", "-m", "pytest", "-q", "-n", "2", "-m", "not slow", "tests"),
                timeout=900,
                cwd=self.worktree or self.repo_root,
            )
            return self._record_gate(
                "G3",
                code == 0,
                code,
                output,
                "explicit supervised broad pytest suite with two workers",
                started,
            )
        smoke_paths = [
            "tests/autonomy/test_dual_mode_control_plane.py",
            "tests/autonomy/test_dual_mode_worktree.py",
            "tests/autonomy/test_dual_mode_provider.py",
            "tests/autonomy/test_dual_mode_state_db.py",
            "tests/autonomy/test_dual_mode_doctor_cli.py",
            "tests/autonomy/test_dual_mode_gates.py",
            "tests/archive/test_cdx_sqlite_archive.py",
            "tests/smoke/test_openvino_backend_smoke.py",
        ]
        smoke_root = self.worktree or self.repo_root
        existing_smoke_paths = [path for path in smoke_paths if (smoke_root / path).is_file()]
        code, output = self._run_command(
            "G3",
            (
                "python",
                "-m",
                "pytest",
                "-q",
                "-m",
                "smoke or not slow",
                *existing_smoke_paths,
            ),
            timeout=900,
            cwd=self.worktree or self.repo_root,
        )
        return self._record_gate(
            "G3",
            code == 0,
            code,
            output,
            "compact smoke pytest profile",
            started,
        )

    def g4_security(self) -> GateResult:
        started = _utcnow()
        findings: list[str] = []
        secret_patterns = (
            re.compile(r"AKIA[0-9A-Z]{16,}"),
            re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
            re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
            re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"),  # pragma: allowlist secret
            re.compile(
                r"(?:password|secret|token|api[_-]?key|private[_-]?key)"
                r"\s*[=:]\s*['\"][^'\"]{8,}['\"]",
                re.IGNORECASE,
            ),
        )
        for path in self.changed_files:
            normalized = path if os.sep == "/" else path.replace("\\", "/")
            normalized = normalized.lower()
            parts = [part for part in normalized.split("/") if part]
            filename = parts[-1] if parts else ""
            prohibited_path = (
                ".git" in parts
                or "governance" in parts
                or "credentials" in parts
                or filename == ".env"
                or filename.startswith(".env.")
                or filename.endswith(".pem")
                or filename.endswith(".key")
            )
            if prohibited_path:
                findings.append(f"prohibited path: {path}")
            absolute = (self.worktree or self.repo_root) / path
            if absolute.is_file():
                try:
                    text = absolute.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    findings.append(f"unreadable changed file: {path}")
                    continue
                scanned_lines = []
                normalized_path = path.lower()
                fixture_allowlist = normalized_path.startswith(
                    (
                        "tests/fixtures/",
                        "tests/data/",
                        "tests/testdata/",
                        "fixtures/",
                        ".codex/baselines/",
                    )
                )
                for line in text.splitlines():
                    if "pragma: allowlist secret" in line.lower() and fixture_allowlist:
                        continue
                    scanned_lines.append(line)
                scanned_text = "\n".join(scanned_lines)
                for pattern in secret_patterns:
                    if pattern.search(scanned_text):
                        findings.append(f"secret pattern in {path}: {pattern.pattern[:80]}")
                        break
                lockfile_name = absolute.name.lower()
                if lockfile_name in {
                    "package-lock.json",
                    "npm-shrinkwrap.json",
                    "pipfile.lock",
                }:
                    try:
                        json.loads(text)
                    except json.JSONDecodeError as exc:
                        findings.append(f"invalid JSON lockfile {path}: {exc}")
                elif lockfile_name in {
                    "uv.lock",
                    "poetry.lock",
                    "cargo.lock",
                }:
                    try:
                        import tomllib

                        tomllib.loads(text)
                    except tomllib.TOMLDecodeError as exc:
                        findings.append(f"invalid TOML lockfile {path}: {exc}")
        output = (
            "\n".join(findings) if findings else "G4 secrets/lockfile/prohibited-file scan passed"
        )
        return self._record_gate(
            "G4",
            not findings,
            10 if findings else 0,
            output,
            (output if findings else "secrets, lockfile and prohibited-file checks"),
            started,
        )

    def g5_integration(
        self,
        *,
        smoke_check: Callable[[], bool] | None = None,
    ) -> GateResult:
        started = _utcnow()
        smoke_root = self.worktree or self.repo_root
        smoke = smoke_check or (
            lambda: self._run_command(
                "G5",
                ("python", "-m", "compileall", "-q", "src"),
                cwd=smoke_root,
            )[0]
            == 0
        )
        if self.worktree is not None and self.commit_sha is not None:
            if self.base_sha is None:
                output = "G5 integration commit requires an exact base revision"
                return self._record_gate("G5", False, 30, output, output, started)
            if self.worktree_manager is None:
                output = "G5 integration requires the prepared worktree manager binding"
                return self._record_gate("G5", False, 30, output, output, started)
            manager = self.worktree_manager
            integration = manager.integrate(
                self.task_id,
                self.worktree,
                self.commit_sha,
                self.base_sha,
                smoke_check=smoke,
                expected_ref=self.expected_ref,
            )
            passed = integration["status"] == "integrated"
            output = json.dumps(integration, sort_keys=True)
            return self._record_gate(
                "G5",
                passed,
                0 if passed else 30,
                output,
                "G5 local fast-forward merge and post-integration smoke",
                started,
            )

        if self.worktree is not None:
            smoke_passed = smoke()
            if not smoke_passed:
                output = "G5 candidate worktree smoke check failed"
                return self._record_gate("G5", False, 30, output, output, started)
            output = "G5 candidate worktree smoke check passed"
            return self._record_gate(
                "G5",
                True,
                0,
                output,
                "G5 candidate worktree smoke gate",
                started,
            )

        try:
            manager = WorktreeManager(
                self.repo_root,
                control_plane=self.control_plane,
            )
            branch = manager.assert_clean_active_checkout()
            del branch
            smoke_passed = smoke()
            if not smoke_passed:
                raise GovernanceDenied("G5 post-integration smoke check failed")
            output = "G5 active checkout clean and smoke check passed"
            return self._record_gate(
                "G5",
                True,
                0,
                output,
                "G5 clean active-checkout smoke gate",
                started,
            )
        except GovernanceDenied as exc:
            output = str(exc)
            return self._record_gate("G5", False, 30, output, output, started)

    def run(
        self,
        *,
        smoke_check: Callable[[], bool] | None = None,
    ) -> list[GateResult]:
        """Execute G0-G5 sequentially and stop at the first failed gate."""

        for gate in self.GATES:
            if gate == "G0":
                result = self.g0_policy()
            elif gate == "G1":
                result = self.g1_parse_format()
            elif gate == "G2":
                result = self.g2_targeted()
            elif gate == "G3":
                result = self.g3_full()
            elif gate == "G4":
                result = self.g4_security()
            else:
                result = self.g5_integration(smoke_check=smoke_check)
            if not result.passed:
                break
        if not self._learning_recorded and record_verification_episode(
            self.db,
            task_id=self.task_id,
            results=self.results,
        ):
            self._learning_recorded = True
        return self.results
