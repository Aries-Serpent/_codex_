"""Ephemeral Git worktrees with clean-check and atomic rollback contracts."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .control_plane import GovernanceControlPlane, GovernanceDenied, validate_task_id


class WorktreeManager:
    """Prepare, commit, integrate, and roll back detached task worktrees."""

    def __init__(
        self,
        repo_root: str | Path,
        *,
        control_plane: GovernanceControlPlane | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.control_plane = control_plane or GovernanceControlPlane(self.repo_root)
        self.worktree_root = self.repo_root / ".codex" / "worktrees"

    def _run(
        self,
        command: tuple[str, ...],
        *,
        cwd: Path | None = None,
        timeout: int = 60,
    ) -> tuple[int, str]:
        argv = self.control_plane.validate_subprocess(command)
        try:
            result = subprocess.run(
                argv,
                cwd=cwd or self.repo_root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            self.control_plane.record_tool_failure(kind="executor", reason="git timeout")
            raise GovernanceDenied("Git worktree operation timed out") from exc
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            is_expected_diff = (
                argv[:2] in (("git", "-C"),)
                and "diff" in argv
                and "--quiet" in argv
                and result.returncode == 1
            )
            if not is_expected_diff:
                self.control_plane.record_tool_failure(kind="executor", reason=output)
        return result.returncode, output.strip()

    def active_branch(self) -> str:
        code, output = self._run(("git", "rev-parse", "--abbrev-ref", "HEAD"))
        if code != 0:
            raise GovernanceDenied("cannot resolve active branch")
        branch = output.strip()
        if not branch or branch == "HEAD":
            raise GovernanceDenied("HEAD is unexpectedly detached")
        return branch

    def head_sha(self) -> str:
        code, output = self._run(("git", "rev-parse", "HEAD"))
        if code != 0:
            raise GovernanceDenied("cannot resolve active HEAD")
        return output.strip()

    def assert_clean_active_checkout(self) -> str:
        code, output = self._run(("git", "status", "--porcelain"))
        if code != 0:
            raise GovernanceDenied("git status failed")
        if output:
            raise GovernanceDenied("active checkout is dirty")
        return self.active_branch()

    def prepare(
        self,
        task_id: str,
        *,
        base_sha: str | None = None,
    ) -> tuple[Path, str, str]:
        """Return ``(worktree, active_branch, base_sha)`` after hard-bound preflight."""

        branch = self.assert_clean_active_checkout()
        active_sha = self.head_sha()
        selected = base_sha or active_sha
        code, resolved = self._run(("git", "rev-parse", "--verify", f"{selected}^{{commit}}"))
        if code != 0:
            raise GovernanceDenied("requested base SHA is invalid")
        base = resolved.strip()
        if base_sha is not None and base != active_sha:
            raise GovernanceDenied("requested base SHA differs from active HEAD")

        safe_task_id = validate_task_id(task_id)
        worktree = (self.worktree_root / safe_task_id).resolve()
        if worktree == self.repo_root or self.repo_root not in worktree.parents:
            raise GovernanceDenied("worktree path escaped repository")
        self.worktree_root.mkdir(parents=True, exist_ok=True)
        if worktree.exists():
            raise GovernanceDenied("task worktree already exists")

        code, output = self._run(
            ("git", "worktree", "add", "--detach", str(worktree), base),
        )
        if code != 0:
            raise GovernanceDenied(f"could not add detached worktree: {output}")
        self.control_plane.record_executor_success()
        return worktree, branch, base

    def _assert_managed_worktree(self, worktree: str | Path) -> Path:
        resolved = Path(worktree).resolve()
        managed_root = self.worktree_root.resolve()
        if resolved == managed_root or managed_root not in resolved.parents:
            raise GovernanceDenied("worktree is outside the managed task root")
        return resolved

    def commit_worktree(self, worktree: str | Path, task_id: str) -> str:
        worktree = self._assert_managed_worktree(worktree)
        code, output = self._run(
            ("git", "-C", str(worktree), "add", "-A"),
            cwd=worktree,
        )
        if code != 0:
            raise GovernanceDenied(f"could not stage worktree result: {output}")
        code, output = self._run(
            ("git", "-C", str(worktree), "diff", "--cached", "--quiet"),
            cwd=worktree,
        )
        if code == 0:
            raise GovernanceDenied("worktree has no committed result")
        code, output = self._run(
            (
                "git",
                "-C",
                str(worktree),
                "commit",
                "--no-gpg-sign",
                "-m",
                f"autonomy: {task_id}",
            ),
            cwd=worktree,
        )
        if code != 0:
            raise GovernanceDenied(f"could not commit worktree result: {output}")
        code, output = self._run(("git", "-C", str(worktree), "rev-parse", "HEAD"), cwd=worktree)
        if code != 0:
            raise GovernanceDenied("could not resolve worktree commit")
        self.control_plane.record_executor_success()
        return output.strip()

    def cleanup_worktree(self, worktree: str | Path) -> None:
        worktree = self._assert_managed_worktree(worktree)
        if worktree.exists():
            for name in (
                "__pycache__",
                ".pytest_cache",
                ".ruff_cache",
                ".mypy_cache",
                ".venv*",
                "node_modules",
                "target",
                "dist",
                "build",
                ".cache",
                "runs",
                "artifacts",
                "mlruns",
                "wandb",
            ):
                for path in worktree.rglob(name):
                    if path.is_dir():
                        shutil.rmtree(path, ignore_errors=True)
                    elif path.is_file():
                        path.unlink(missing_ok=True)
            clean_code, clean_output = self._run(
                ("git", "-C", str(worktree), "clean", "-ffdX"),
                cwd=worktree,
            )
            if clean_code != 0:
                raise GovernanceDenied(f"could not reclaim worktree caches: {clean_output}")
            remove_code, remove_output = self._run(
                ("git", "worktree", "remove", "--force", str(worktree))
            )
            if remove_code != 0:
                raise GovernanceDenied(f"could not remove worktree: {remove_output}")
        prune_code, prune_output = self._run(("git", "worktree", "prune"))
        if prune_code != 0:
            raise GovernanceDenied(f"could not prune worktrees: {prune_output}")

    def preserve_failure_artifact(self, task_id: str, payload: dict[str, object]) -> Path:
        safe_task_id = validate_task_id(task_id)
        artifact_dir = self.repo_root / ".codex" / "reports" / "autonomy"
        artifact = artifact_dir / f"{safe_task_id}.json"
        self.control_plane.validate_mutation(artifact)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        content = json.dumps(
            {
                "task_id": task_id,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                **payload,
            },
            indent=2,
            sort_keys=True,
        )
        artifact.write_text(content + "\n", encoding="utf-8")
        return artifact

    def rollback(
        self,
        task_id: str,
        worktree: str | Path,
        base_sha: str,
        *,
        reason: str,
        known_heads: tuple[str, ...] = (),
    ) -> Path:
        merge_head = self.repo_root / ".git" / "MERGE_HEAD"
        if merge_head.is_file():
            merge_abort_code, merge_abort_output = self._run(("git", "merge", "--abort"))
            del merge_abort_code, merge_abort_output
        active_sha = self.head_sha()
        tracked_status_code, tracked_status = self._run(
            ("git", "status", "--porcelain", "--untracked-files=no")
        )
        full_status_code, full_status = self._run(("git", "status", "--porcelain"))
        status_error = tracked_status_code != 0 or full_status_code != 0
        has_tracked_changes = bool(tracked_status.strip())
        has_untracked_changes = bool(full_status.strip()) and not has_tracked_changes
        allowed_heads = set(known_heads)
        allowed_heads.add(base_sha)
        rollback_performed = (
            active_sha in allowed_heads and not status_error and not has_tracked_changes
        )
        cleanup_error = ""
        if rollback_performed:
            reset_code, reset_output = self._run(("git", "reset", "--hard", base_sha))
            if reset_code != 0:
                cleanup_error = f"atomic rollback failed: {reset_output}"
            elif not has_untracked_changes:
                clean_code, clean_output = self._run(("git", "clean", "-ffd"))
                if clean_code != 0:
                    cleanup_error = f"atomic rollback cleanup failed: {clean_output}"
        elif status_error or has_tracked_changes:
            cleanup_error = "concurrent tracked worktree changes prevented rollback"
        try:
            self.cleanup_worktree(worktree)
        except GovernanceDenied as exc:
            cleanup_error = f"{cleanup_error}; worktree cleanup failed: {exc}".strip("; ")
        artifact = self.preserve_failure_artifact(
            task_id,
            {
                "status": "rollback_completed",
                "base_sha": base_sha,
                "active_sha": active_sha,
                "rollback_performed": rollback_performed,
                "concurrent_head_preserved": not rollback_performed,
                "reason": reason,
                "cleanup_error": cleanup_error or None,
            },
        )
        if cleanup_error:
            raise GovernanceDenied(cleanup_error)
        return artifact

    def integrate(
        self,
        task_id: str,
        worktree: str | Path,
        commit_sha: str,
        base_sha: str,
        *,
        smoke_check: Callable[[], bool] | None = None,
    ) -> dict[str, object]:
        """Fast-forward one committed worktree result into a clean active checkout."""

        branch = self.assert_clean_active_checkout()
        active_sha = self.head_sha()
        if active_sha != base_sha:
            return {
                "status": "rollback_completed",
                "artifact": str(
                    self.rollback(
                        task_id,
                        worktree,
                        base_sha,
                        reason="active HEAD changed before G5 integration",
                        known_heads=(base_sha, commit_sha),
                    )
                ),
            }
        code, output = self._run(("git", "merge", "--ff-only", commit_sha))
        if code != 0:
            artifact = self.rollback(
                task_id,
                worktree,
                base_sha,
                reason=f"G5 fast-forward conflict: {output}",
                known_heads=(base_sha, commit_sha),
            )
            return {"status": "rollback_completed", "artifact": str(artifact)}

        if smoke_check is not None:
            try:
                smoke_passed = smoke_check()
            except Exception as exc:
                smoke_passed = False
                smoke_error = str(exc)
            else:
                smoke_error = ""
            if not smoke_passed:
                artifact = self.rollback(
                    task_id,
                    worktree,
                    base_sha,
                    reason=f"post-integration smoke check failed: {smoke_error}",
                    known_heads=(base_sha, commit_sha),
                )
                return {"status": "rollback_completed", "artifact": str(artifact)}

        self.cleanup_worktree(worktree)
        return {
            "status": "integrated",
            "branch": branch,
            "base_sha": base_sha,
            "commit_sha": commit_sha,
            "head_sha": self.head_sha(),
        }
