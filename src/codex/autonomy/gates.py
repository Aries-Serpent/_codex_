"""Typed deterministic G0-G5 verification gate chain."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .control_plane import GovernanceControlPlane, GovernanceDenied
from .state_db import UnifiedStateDB
from .worktree import WorktreeManager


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
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.profile = profile
        self.task_id = task_id or f"verify-{uuid.uuid4().hex[:12]}"
        self.base_sha = base_sha
        self.head_sha = head_sha or "HEAD"
        self.worktree = Path(worktree).resolve() if worktree is not None else None
        self.commit_sha = commit_sha
        self.control_plane = control_plane or GovernanceControlPlane(
            self.repo_root,
            profile=profile,
            task_id=self.task_id,
        )
        self.db = UnifiedStateDB(self.repo_root, db_path)
        self.results: list[GateResult] = []
        self.changed_files = self._changed_files()

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "GateRunner":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _offline_env(self) -> dict[str, str]:
        env = dict(os.environ)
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

    def _changed_files(self) -> tuple[str, ...]:
        command = ("git", "diff", "--name-only", "HEAD")
        if self.base_sha:
            command = ("git", "diff", "--name-only", self.base_sha, self.head_sha)
        try:
            argv = self.control_plane.validate_subprocess(command)
            result = subprocess.run(
                argv,
                cwd=self.worktree or self.repo_root,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (GovernanceDenied, subprocess.TimeoutExpired):
            return ()
        if result.returncode != 0:
            return ()
        staged = subprocess.run(
            ("git", "diff", "--cached", "--name-only", "HEAD"),
            cwd=self.worktree or self.repo_root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        values = {
            line.strip().replace("\\", "/")
            for line in result.stdout.splitlines()
            if line.strip()
        }
        if staged.returncode == 0:
            values.update(
                line.strip().replace("\\", "/")
                for line in staged.stdout.splitlines()
                if line.strip()
            )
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
            argv = self.control_plane.validate_subprocess(tuple(command))
        except GovernanceDenied as exc:
            self.control_plane.record_tool_failure(
                kind="executor",
                reason=str(exc),
            )
            return 10, str(exc)
        try:
            result = subprocess.run(
                argv,
                cwd=cwd or self.repo_root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=self._offline_env(),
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
        evidence_dir.mkdir(parents=True, exist_ok=True)
        evidence_path = evidence_dir / f"{gate}.json"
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
        evidence_path = self._write_evidence(
            gate,
            passed,
            exit_code,
            output,
            detail,
            started_at,
            finished_at,
        )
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
        self.db.record_run(
            run_id=f"{self.task_id}:{gate}",
            task_id=self.task_id,
            gate=gate,
            passed=passed,
            exit_code=exit_code,
            evidence_path=str(evidence_path),
            changed_files=self.changed_files,
            hashes={"output_sha256": output_hash},
            started_at=started_at,
            finished_at=finished_at,
        )
        return result

    def g0_policy(self) -> GateResult:
        started = _utcnow()
        try:
            self.control_plane.assert_task_within_bounds()
            if self.changed_files:
                self.control_plane.validate_diff(
                    "".join(
                        f"+++ b/{path}\n"
                        for path in self.changed_files
                    )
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
        test_paths: list[str] = []
        for path in self.changed_files:
            if path.startswith("tests/") and path.endswith(".py"):
                test_paths.append(path)
            elif path.startswith("src/codex/autonomy/"):
                test_paths.append("tests/autonomy")
            elif path.startswith("scripts/cognitive/healing_loop.py"):
                test_paths.append("tests/autonomy")
            elif path.startswith("scripts/archive/"):
                test_paths.append("tests/archive/test_cdx_sqlite_archive.py")
            elif path.startswith("scripts/ci/"):
                test_paths.append("tests/ci")
        test_paths = list(dict.fromkeys(test_paths))
        if not test_paths:
            test_paths = ["tests/autonomy"]
        existing: list[str] = []
        route_root = self.worktree or self.repo_root
        for route in test_paths:
            route_path = route_root / route
            if route == "tests/autonomy":
                existing.extend(
                    str(path.relative_to(route_root))
                    for path in sorted(route_path.glob("test_dual_mode_*.py"))
                )
            elif route_path.is_file():
                existing.append(route)
            elif route_path.is_dir():
                existing.append(route)
        if not existing:
            code, output = self._run_command(
                "G2",
                ("python", "scripts/ci/test_impact.py", "--json"),
                cwd=route_root,
            )
            if code == 0:
                try:
                    report = json.loads(output)
                    candidates = report.get("primary_tests", [])
                    for candidate in candidates:
                        if candidate.startswith("tests/") and "*" not in candidate:
                            candidate_path = route_root / candidate
                            if candidate_path.is_file() or candidate_path.is_dir():
                                existing.append(candidate)
                except json.JSONDecodeError:
                    pass
        if not existing:
            output = "G2 targeted test routing found no existing test module"
            return self._record_gate("G2", False, 10, output, output, started)
        code, output = self._run_command(
            "G2",
            ("python", "-m", "pytest", "-q", *sorted(set(existing))),
            cwd=self.worktree or self.repo_root,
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
        existing_smoke_paths = [
            path for path in smoke_paths if (smoke_root / path).is_file()
        ]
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
            "full smoke pytest suite",
            started,
        )

    def g4_security(self) -> GateResult:
        started = _utcnow()
        findings: list[str] = []
        forbidden = (".git/", "governance/", ".env", ".pem", ".key", "credentials")
        for path in self.changed_files:
            normalized = path.lower().replace("\\", "/")
            if any(token in normalized for token in forbidden):
                findings.append(f"prohibited path: {path}")
            absolute = (self.worktree or self.repo_root) / path
            if absolute.is_file():
                try:
                    text = absolute.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for marker in (
                    "BEGIN PRIVATE KEY",  # pragma: allowlist secret -- detector marker
                    "AKIA",
                    "GITHUB_TOKEN=",
                    "GH_TOKEN=",
                ):
                    if marker in text:
                        findings.append(f"secret marker in {path}: {marker}")
        output = "\n".join(findings) if findings else "G4 secrets/lockfile/prohibited-file scan passed"
        return self._record_gate(
            "G4",
            not findings,
            10 if findings else 0,
            output,
            "secrets, lockfile and prohibited-file checks",
            started,
        )

    def g5_integration(
        self,
        *,
        smoke_check: Callable[[], bool] | None = None,
    ) -> GateResult:
        started = _utcnow()
        smoke = smoke_check or (
            lambda: self._run_command(
                "G5",
                ("python", "-m", "compileall", "-q", "src"),
                cwd=self.repo_root,
            )[0]
            == 0
        )
        if self.worktree is not None and self.commit_sha is not None:
            manager = WorktreeManager(
                self.repo_root,
                control_plane=self.control_plane,
            )
            assert self.base_sha is not None
            integration = manager.integrate(
                self.task_id,
                self.worktree,
                self.commit_sha,
                self.base_sha,
                smoke_check=smoke,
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
        return self.results
