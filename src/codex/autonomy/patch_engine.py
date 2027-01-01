"""Deterministic patch engine; the only autonomous file-mutation component."""

from __future__ import annotations

import difflib
import subprocess
from pathlib import Path

from .control_plane import (
    GovernanceControlPlane,
    GovernanceDenied,
    PatchAttempt,
    scrub_subprocess_environment,
)


class DeterministicPatchEngine:
    """Create and apply candidate diffs inside an isolated Git worktree."""

    def __init__(self, control_plane: GovernanceControlPlane) -> None:
        self.control_plane = control_plane

    def create_file_patch(self, relative_path: str, old_text: str, new_text: str) -> PatchAttempt:
        old = old_text.splitlines(keepends=True)
        new = new_text.splitlines(keepends=True)
        diff = "".join(
            difflib.unified_diff(
                old,
                new,
                fromfile=f"a/{relative_path}",
                tofile=f"b/{relative_path}",
                lineterm="\n",
            )
        )
        return self.control_plane.record_patch_attempt(diff)

    def check_candidate_diff(self, worktree: str | Path, diff_text: str) -> PatchAttempt:
        """Run only git apply --check and return the bounded patch attempt."""

        worktree_root = self.control_plane.validate_managed_worktree(worktree)
        attempt = self.control_plane.record_patch_attempt(diff_text)
        for relative in attempt.changed_files:
            self.control_plane.assert_mutation_allowed(relative, worktree=worktree_root)

        check_command = self.control_plane.validate_subprocess(
            ("git", "-C", str(worktree_root), "apply", "--check", "-")
        )
        try:
            self.control_plane.authorize_executor_call()
            check = subprocess.run(
                check_command,
                input=diff_text,
                text=True,
                cwd=worktree_root,
                capture_output=True,
                timeout=30,
                check=False,
                env=scrub_subprocess_environment(),
            )
            if check.returncode != 0:
                self.control_plane.record_tool_failure(kind="executor", reason=check.stderr)
                raise GovernanceDenied(
                    f"candidate diff failed git apply --check: {check.stderr.strip()}"
                )
            self.control_plane.record_executor_success()
        except subprocess.TimeoutExpired as exc:
            self.control_plane.record_tool_failure(kind="executor", reason="patch check timeout")
            raise GovernanceDenied("candidate diff apply-check timed out") from exc
        return attempt

    def apply_check_candidate_diff(self, worktree: str | Path, diff_text: str) -> PatchAttempt:
        """Compatibility alias for the non-mutating candidate apply check."""

        return self.check_candidate_diff(worktree, diff_text)

    def apply_candidate_diff(self, worktree: str | Path, diff_text: str) -> PatchAttempt:
        worktree_root = self.control_plane.validate_managed_worktree(worktree)
        attempt = self.control_plane.record_patch_attempt(diff_text)
        for relative in attempt.changed_files:
            self.control_plane.assert_mutation_allowed(relative, worktree=worktree_root)

        check_command = self.control_plane.validate_subprocess(
            ("git", "-C", str(worktree_root), "apply", "--check", "-")
        )
        apply_command = self.control_plane.validate_subprocess(
            ("git", "-C", str(worktree_root), "apply", "-")
        )
        try:
            self.control_plane.authorize_executor_call()
            check = subprocess.run(
                check_command,
                input=diff_text,
                text=True,
                cwd=worktree_root,
                capture_output=True,
                timeout=30,
                check=False,
                env=scrub_subprocess_environment(),
            )
            if check.returncode != 0:
                self.control_plane.record_tool_failure(kind="executor", reason=check.stderr)
                raise GovernanceDenied(
                    f"candidate diff failed git apply --check: {check.stderr.strip()}"
                )
            self.control_plane.record_executor_success()
            self.control_plane.authorize_executor_call()
            applied = subprocess.run(
                apply_command,
                input=diff_text,
                text=True,
                cwd=worktree_root,
                capture_output=True,
                timeout=30,
                check=False,
                env=scrub_subprocess_environment(),
            )
            if applied.returncode != 0:
                self.control_plane.record_tool_failure(kind="executor", reason=applied.stderr)
                raise GovernanceDenied(
                    f"candidate diff could not be applied: {applied.stderr.strip()}"
                )
            try:
                for relative in attempt.changed_files:
                    self.control_plane.assert_mutation_allowed(relative, worktree=worktree_root)
            except GovernanceDenied:
                restore_commands = (
                    ("git", "-C", str(worktree_root), "reset", "--hard", "HEAD"),
                    ("git", "-C", str(worktree_root), "clean", "-ffd"),
                )
                restore_errors: list[str] = []
                for restore_command in restore_commands:
                    self.control_plane.authorize_executor_call()
                    restored = subprocess.run(
                        self.control_plane.validate_subprocess(restore_command),
                        cwd=worktree_root,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                        env=scrub_subprocess_environment(),
                    )
                    if restored.returncode != 0:
                        self.control_plane.record_tool_failure(
                            kind="executor", reason=restored.stderr
                        )
                        restore_errors.append(restored.stderr.strip())
                    else:
                        self.control_plane.record_executor_success()
                if restore_errors:
                    raise GovernanceDenied(
                        "post-apply validation failed and worktree restore failed: "
                        + "; ".join(restore_errors)
                    )
                raise
        except subprocess.TimeoutExpired as exc:
            self.control_plane.record_tool_failure(kind="executor", reason="patch timeout")
            raise GovernanceDenied("deterministic patch timeout") from exc
        self.control_plane.record_executor_success()
        return attempt
