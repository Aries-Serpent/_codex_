"""Ephemeral Git worktrees with clean-check and atomic rollback contracts."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .control_plane import (
    GovernanceControlPlane,
    GovernanceDenied,
    scrub_subprocess_environment,
    validate_git_revision,
    validate_task_id,
)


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
        self._prepared_refs: dict[Path, str] = {}

    def _run(
        self,
        command: tuple[str, ...],
        *,
        cwd: Path | None = None,
        timeout: int = 60,
        for_cleanup: bool = False,
        expected_head: str | None = None,
        expected_ref: str | None = None,
    ) -> tuple[int, str]:
        if for_cleanup:
            is_worktree_clean = (
                len(command) == 5
                and command[0:2] == ("git", "-C")
                and command[3:] == ("clean", "-ffdX")
            )
            is_worktree_remove = len(command) == 5 and command[:4] == (
                "git",
                "worktree",
                "remove",
                "--force",
            )
            if not (is_worktree_clean or is_worktree_remove):
                raise GovernanceDenied("cleanup bypass is not allowed for this Git command")
            if is_worktree_clean:
                validated_target = self.control_plane.validate_managed_worktree(
                    command[2],
                    for_cleanup=True,
                )
                command = (*command[:2], str(validated_target), *command[3:])
            if is_worktree_remove:
                validated_target = self.control_plane.validate_managed_worktree(
                    command[4],
                    for_cleanup=True,
                )
                command = (*command[:4], str(validated_target))
        argv = self.control_plane.validate_subprocess(
            command,
            for_cleanup=for_cleanup,
            import_root=cwd or self.repo_root,
        )
        if not for_cleanup:
            self.control_plane.authorize_executor_call()
        if expected_ref is not None:
            expected_ref = validate_git_revision(expected_ref)
            if not expected_ref.startswith("refs/heads/"):
                raise GovernanceDenied("rollback branch ref must be a local branch")
            ref_argv = self.control_plane.validate_subprocess(("git", "symbolic-ref", "-q", "HEAD"))
            try:
                ref_result = subprocess.run(
                    ref_argv,
                    cwd=self.repo_root,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                    env=scrub_subprocess_environment(),
                )
            except subprocess.TimeoutExpired as exc:
                self.control_plane.record_tool_failure(
                    kind="executor", reason="branch precheck timeout"
                )
                raise GovernanceDenied("rollback branch precheck timed out") from exc
            if ref_result.returncode != 0 or ref_result.stdout.rstrip("\r\n") != expected_ref:
                self.control_plane.record_tool_failure(
                    kind="executor", reason="active branch precheck mismatch"
                )
                raise GovernanceDenied("active branch changed before rollback")
            self.control_plane.record_executor_success()
        if expected_head is not None:
            if command[:2] not in {
                ("git", "read-tree"),
                ("git", "merge"),
                ("git", "update-ref"),
            }:
                raise GovernanceDenied("expected HEAD is only valid for guarded checkout or merge")
            expected_head = validate_git_revision(expected_head)
            head_argv = self.control_plane.validate_subprocess(("git", "rev-parse", "HEAD"))
            try:
                head_result = subprocess.run(
                    head_argv,
                    cwd=self.repo_root,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                    env=scrub_subprocess_environment(),
                )
            except subprocess.TimeoutExpired as exc:
                self.control_plane.record_tool_failure(
                    kind="executor", reason="HEAD precheck timeout"
                )
                raise GovernanceDenied("rollback HEAD precheck timed out") from exc
            if head_result.returncode != 0 or head_result.stdout.rstrip("\r\n") != expected_head:
                self.control_plane.record_tool_failure(
                    kind="executor",
                    reason=head_result.stderr or "active HEAD precheck mismatch",
                )
                raise GovernanceDenied("active HEAD changed before rollback reset")
            self.control_plane.record_executor_success()
        execution_cwd = self.repo_root if for_cleanup else (cwd or self.repo_root)
        try:
            result = subprocess.run(
                argv,
                cwd=execution_cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=scrub_subprocess_environment(import_root=execution_cwd),
            )
        except subprocess.TimeoutExpired as exc:
            if not for_cleanup:
                self.control_plane.record_tool_failure(kind="executor", reason="git timeout")
            raise GovernanceDenied("Git worktree operation timed out") from exc
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            is_expected_diff = (
                len(argv) >= 4
                and Path(argv[0]).name == "git"
                and argv[1:2] == ("-C",)
                and "diff" in argv
                and "--quiet" in argv
                and result.returncode == 1
            )
            if not is_expected_diff and not for_cleanup:
                self.control_plane.record_tool_failure(kind="executor", reason=output)
        if (result.returncode == 0 or is_expected_diff) and not for_cleanup:
            self.control_plane.record_executor_success()
        return result.returncode, output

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

    def _assert_safe_checkout_drivers(self, tree_root: Path | None = None) -> None:
        root = tree_root or self.repo_root
        config_values: list[str] = []
        code, local_output = self._run(
            ("git", "config", "--local", "--null", "--list"),
            cwd=root,
        )
        if code != 0:
            raise GovernanceDenied("could not inspect repository checkout configuration")
        config_values.extend(local_output.split("\0"))
        worktree_config_enabled = any(
            (
                entry.split("\n", 1)[0].strip().lower() == "extensions.worktreeconfig"
                and (
                    len(entry.split("\n", 1)) == 1
                    or entry.split("\n", 1)[1].strip().lower() in {"true", "yes", "on", "1"}
                )
            )
            for entry in local_output.split("\0")
            if entry
        )
        if worktree_config_enabled:
            path_code, config_path_output = self._run(
                ("git", "rev-parse", "--git-path", "config.worktree"),
                cwd=root,
            )
            if path_code != 0:
                raise GovernanceDenied("could not resolve worktree checkout configuration")
            config_path = Path(config_path_output.rstrip("\r\n"))
            if not config_path.is_absolute():
                config_path = root / config_path
            if config_path.is_file():
                code, worktree_output = self._run(
                    ("git", "config", "--worktree", "--null", "--list"),
                    cwd=root,
                )
                if code != 0:
                    raise GovernanceDenied("could not inspect worktree checkout configuration")
                config_values.extend(worktree_output.split("\0"))
        for entry in config_values:
            key = entry.split("\n", 1)[0].strip().lower()
            if key.startswith("filter."):
                raise GovernanceDenied("repository checkout filter drivers are prohibited")

        attribute_paths: list[Path] = []
        git_info_attributes = self.repo_root / ".git" / "info" / "attributes"
        if git_info_attributes.is_file():
            attribute_paths.append(git_info_attributes)
        for current_root, directory_names, filenames in os.walk(root):
            current = Path(current_root)
            directory_names[:] = [
                name
                for name in directory_names
                if name != ".git"
                and not (current == self.repo_root / ".codex" and name == "worktrees")
            ]
            if ".gitattributes" in filenames:
                attribute_paths.append(current / ".gitattributes")
        for path in attribute_paths:
            try:
                content = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise GovernanceDenied("could not inspect checkout attributes") from exc
            if any(
                not line.lstrip().startswith("#") and re.search(r"(?:^|\s)filter=", line)
                for line in content.splitlines()
            ):
                raise GovernanceDenied("repository attributes cannot invoke filter drivers")

    def prepare(
        self,
        task_id: str,
        *,
        base_sha: str | None = None,
    ) -> tuple[Path, str, str]:
        """Return ``(worktree, active_branch, base_sha)`` after hard-bound preflight."""

        managed_root = self.control_plane.validate_managed_worktree_root()
        self._assert_safe_checkout_drivers()
        branch = self.assert_clean_active_checkout()
        active_sha = self.head_sha()
        selected = validate_git_revision(base_sha or active_sha)
        code, resolved = self._run(
            ("git", "rev-parse", "--verify", "--end-of-options", f"{selected}^{{commit}}")
        )
        if code != 0:
            raise GovernanceDenied("requested base SHA is invalid")
        base = resolved.strip()
        if base_sha is not None and base != active_sha:
            raise GovernanceDenied("requested base SHA differs from active HEAD")

        safe_task_id = validate_task_id(task_id)
        worktree = (managed_root / safe_task_id).absolute()
        if worktree == self.repo_root or self.repo_root not in worktree.parents:
            raise GovernanceDenied("worktree path escaped repository")
        managed_root.mkdir(parents=True, exist_ok=True)
        if worktree.exists():
            raise GovernanceDenied("task worktree already exists")

        code, output = self._run(
            ("git", "worktree", "add", "--detach", str(worktree), base),
        )
        if code != 0:
            raise GovernanceDenied(f"could not add detached worktree: {output}")
        self.control_plane.record_executor_success()
        self._prepared_refs[worktree] = f"refs/heads/{branch}"
        return worktree, branch, base

    def _assert_managed_worktree(
        self,
        worktree: str | Path,
        *,
        for_cleanup: bool = False,
    ) -> Path:
        return self.control_plane.validate_managed_worktree(
            worktree,
            for_cleanup=for_cleanup,
        )

    def _status_mutation_paths(self, worktree: Path) -> tuple[str, ...]:
        code, output = self._run(
            (
                "git",
                "-C",
                str(worktree),
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=all",
            ),
            cwd=worktree,
        )
        if code != 0:
            raise GovernanceDenied(f"could not enumerate worktree mutations: {output}")

        paths: list[str] = []
        fields = output.split("\0")
        index = 0
        while index < len(fields):
            entry = fields[index]
            index += 1
            if not entry:
                continue
            status = entry[:2]
            if len(entry) >= 4:
                path = entry[3:]
                if path:
                    paths.append(path)
            if "R" in status or "C" in status:
                if index < len(fields) and fields[index]:
                    old_path = fields[index]
                    index += 1
                    paths.append(old_path)
        return tuple(sorted(set(paths)))

    def _validate_worktree_mutations(self, worktree: Path) -> None:
        for relative in self._status_mutation_paths(worktree):
            self.control_plane.assert_mutation_allowed(relative, worktree=worktree)

    def commit_worktree(self, worktree: str | Path, task_id: str) -> str:
        worktree = self._assert_managed_worktree(worktree)
        self._assert_safe_checkout_drivers(worktree)
        self._validate_worktree_mutations(worktree)
        code, output = self._run(
            ("git", "-C", str(worktree), "add", "-A"),
            cwd=worktree,
        )
        if code != 0:
            raise GovernanceDenied(f"could not stage worktree result: {output}")
        code, output = self._run(
            (
                "git",
                "-C",
                str(worktree),
                "diff",
                "--cached",
                "--name-only",
                "-z",
                "--diff-filter=ACDMRTUXB",
            ),
            cwd=worktree,
        )
        if code != 0:
            raise GovernanceDenied(f"could not enumerate staged worktree result: {output}")
        for relative in sorted({path for path in output.split("\0") if path}):
            self.control_plane.assert_mutation_allowed(relative, worktree=worktree)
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
        worktree = self._assert_managed_worktree(worktree, for_cleanup=True)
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
                for_cleanup=True,
            )
            if clean_code != 0:
                raise GovernanceDenied(f"could not reclaim worktree caches: {clean_output}")
            remove_code, remove_output = self._run(
                ("git", "worktree", "remove", "--force", str(worktree)),
                for_cleanup=True,
            )
            if remove_code != 0:
                raise GovernanceDenied(f"could not remove worktree: {remove_output}")
        self._prepared_refs.pop(worktree, None)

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
        expected_ref: str | None = None,
    ) -> Path:
        base_sha = validate_git_revision(base_sha)
        validate_task_id(task_id)
        worktree = self._assert_managed_worktree(worktree)
        recorded_ref = self._prepared_refs.get(worktree)
        if recorded_ref is not None and expected_ref is not None and expected_ref != recorded_ref:
            self.cleanup_worktree(worktree)
            raise GovernanceDenied("rollback ref differs from the ref recorded at prepare time")
        expected_ref = recorded_ref or expected_ref
        if expected_ref is None:
            self.cleanup_worktree(worktree)
            raise GovernanceDenied("rollback requires the branch ref recorded at prepare time")
        try:
            expected_ref = validate_git_revision(expected_ref)
            if not expected_ref.startswith("refs/heads/"):
                raise GovernanceDenied("rollback branch ref must be a local branch")
        except GovernanceDenied:
            self.cleanup_worktree(worktree)
            raise
        git_marker = self.repo_root / ".git"
        merge_in_progress = False
        if git_marker.is_dir():
            merge_in_progress = (git_marker / "MERGE_HEAD").is_file()
        elif git_marker.is_file():
            try:
                gitdir_value = git_marker.read_text(encoding="utf-8").rstrip("\r\n")
            except OSError:
                merge_in_progress = True
            else:
                if not gitdir_value.lower().startswith("gitdir:"):
                    merge_in_progress = True
                else:
                    gitdir_path = gitdir_value.split(":", 1)[1]
                    if gitdir_path.startswith(" "):
                        gitdir_path = gitdir_path[1:]
                    git_dir = Path(gitdir_path)
                    if not git_dir.is_absolute():
                        git_dir = git_marker.parent / git_dir
                    merge_in_progress = (git_dir / "MERGE_HEAD").is_file()
        code, active_output = self._run(("git", "rev-parse", "HEAD"))
        if code != 0:
            raise GovernanceDenied("could not resolve active HEAD before rollback")
        active_sha = active_output.rstrip("\r\n")
        try:
            self._assert_safe_checkout_drivers()
        except GovernanceDenied as exc:
            checkout_driver_error: str | None = str(exc)
        else:
            checkout_driver_error = None
        tracked_status_code, tracked_status = self._run(
            ("git", "status", "--porcelain", "--untracked-files=no")
        )
        status_error = tracked_status_code != 0 or checkout_driver_error is not None
        has_tracked_changes = bool(tracked_status.strip())
        allowed_heads = set(known_heads)
        allowed_heads.add(base_sha)
        untracked_code, untracked_output = self._run(
            ("git", "ls-files", "--others", "--exclude-standard", "-z")
        )
        ignored_code, ignored_output = self._run(
            ("git", "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
        )
        base_tree_code, base_tree_output = self._run(
            ("git", "ls-tree", "-r", "--name-only", "-z", base_sha)
        )
        untracked_paths = {
            path
            for output in (untracked_output, ignored_output)
            for path in output.split("\0")
            if path
        }
        base_paths = {path for path in base_tree_output.split("\0") if path}
        collision = any(
            base_path == untracked_path
            or base_path.startswith(f"{untracked_path}/")
            or untracked_path.startswith(f"{base_path}/")
            for untracked_path in untracked_paths
            for base_path in base_paths
        )
        status_error = (
            status_error or untracked_code != 0 or ignored_code != 0 or base_tree_code != 0
        )
        rollback_performed = (
            active_sha in allowed_heads
            and not status_error
            and not has_tracked_changes
            and not collision
            and not merge_in_progress
        )
        cleanup_error = ""
        ref_moved = False
        if rollback_performed:
            if expected_ref is None:
                rollback_performed = False
                cleanup_error = "original branch ref unavailable"
            else:
                try:
                    reset_code, reset_output = self._run(
                        ("git", "read-tree", "-m", "-u", active_sha, base_sha),
                        expected_head=active_sha,
                        expected_ref=expected_ref,
                    )
                except GovernanceDenied as exc:
                    rollback_performed = False
                    cleanup_error = f"atomic rollback refused: {exc}"
                else:
                    if reset_code != 0:
                        rollback_performed = False
                        cleanup_error = f"atomic rollback failed: {reset_output}"
                    else:
                        try:
                            ref_code, ref_output = self._run(
                                (
                                    "git",
                                    "update-ref",
                                    "-m",
                                    "codex autonomy rollback",
                                    expected_ref,
                                    base_sha,
                                    active_sha,
                                ),
                                expected_head=active_sha,
                                expected_ref=expected_ref,
                            )
                        except GovernanceDenied as exc:
                            rollback_performed = False
                            cleanup_error = f"atomic rollback ref guard refused: {exc}"
                            try:
                                restore_code, restore_output = self._run(
                                    (
                                        "git",
                                        "read-tree",
                                        "-m",
                                        "-u",
                                        base_sha,
                                        active_sha,
                                    )
                                )
                            except GovernanceDenied as restore_exc:
                                cleanup_error = (
                                    f"{cleanup_error}; active checkout recovery refused: "
                                    f"{restore_exc}"
                                )
                            else:
                                if restore_code != 0:
                                    cleanup_error = (
                                        f"{cleanup_error}; active checkout recovery failed: "
                                        f"{restore_output}"
                                    )
                            post_ref_code, post_ref_output = self._run(
                                ("git", "symbolic-ref", "-q", "HEAD")
                            )
                            post_head_code, post_head_output = self._run(
                                ("git", "rev-parse", "HEAD")
                            )
                            post_ref = post_ref_output.rstrip("\r\n")
                            post_head = post_head_output.rstrip("\r\n")
                            if (
                                post_ref_code == 0
                                and post_head_code == 0
                                and post_ref != expected_ref
                                and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", post_head)
                            ):
                                recovery_code, recovery_output = self._run(
                                    ("git", "read-tree", "-m", "-u", base_sha, post_head)
                                )
                                if recovery_code != 0:
                                    cleanup_error = (
                                        f"{cleanup_error}; active checkout recovery failed: "
                                        f"{recovery_output}"
                                    )
                        else:
                            if ref_code != 0:
                                rollback_performed = False
                                cleanup_error = f"atomic rollback ref guard failed: {ref_output}"
                                restore_code, restore_output = self._run(
                                    (
                                        "git",
                                        "read-tree",
                                        "-m",
                                        "-u",
                                        base_sha,
                                        active_sha,
                                    )
                                )
                                if restore_code != 0:
                                    cleanup_error = (
                                        f"{cleanup_error}; active checkout recovery failed: "
                                        f"{restore_output}"
                                    )
                            else:
                                ref_moved = True
                                post_ref_code, post_ref_output = self._run(
                                    ("git", "symbolic-ref", "-q", "HEAD")
                                )
                                post_head_code, post_head_output = self._run(
                                    ("git", "rev-parse", "HEAD")
                                )
                                post_ref = post_ref_output.rstrip("\r\n")
                                post_head = post_head_output.rstrip("\r\n")
                                if (
                                    post_ref_code != 0
                                    or post_ref != expected_ref
                                    or post_head_code != 0
                                    or post_head != base_sha
                                ):
                                    rollback_performed = False
                                    cleanup_error = (
                                        "active branch or HEAD changed during rollback checkout"
                                    )
                if not rollback_performed and ref_moved:
                    restore_code, restore_output = self._run(
                        (
                            "git",
                            "update-ref",
                            "-m",
                            "codex autonomy rollback restore",
                            expected_ref,
                            active_sha,
                            base_sha,
                        ),
                        expected_head=base_sha,
                        expected_ref=expected_ref,
                    )
                    if restore_code != 0:
                        cleanup_error = (
                            f"{cleanup_error}; original HEAD restoration failed: {restore_output}"
                        )
        elif merge_in_progress:
            cleanup_error = "concurrent merge state prevented rollback"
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
        expected_ref: str | None = None,
    ) -> dict[str, object]:
        """Fast-forward one committed worktree result into a clean active checkout."""

        worktree = self._assert_managed_worktree(worktree)
        recorded_ref = self._prepared_refs.get(worktree)
        if recorded_ref is not None and expected_ref is not None and expected_ref != recorded_ref:
            self.cleanup_worktree(worktree)
            raise GovernanceDenied("integration ref differs from the ref recorded at prepare time")
        expected_ref = recorded_ref or expected_ref
        if expected_ref is None:
            self.cleanup_worktree(worktree)
            raise GovernanceDenied("integration requires the branch ref recorded at prepare time")
        try:
            expected_ref = validate_git_revision(expected_ref)
            if not expected_ref.startswith("refs/heads/"):
                raise GovernanceDenied("integration branch ref must be a local branch")
        except GovernanceDenied:
            self.cleanup_worktree(worktree)
            raise
        try:
            self._assert_safe_checkout_drivers(worktree)
            self._assert_safe_checkout_drivers()
            branch = self.assert_clean_active_checkout()
            if f"refs/heads/{branch}" != expected_ref:
                raise GovernanceDenied(
                    "active branch differs from the branch recorded at prepare time"
                )
            active_sha = self.head_sha()
            base_sha = validate_git_revision(base_sha)
            commit_sha = validate_git_revision(commit_sha)
            commit_code, worktree_head = self._run(
                ("git", "-C", str(worktree), "rev-parse", "HEAD"),
                cwd=worktree,
            )
            if commit_code != 0 or worktree_head.strip() != commit_sha:
                raise GovernanceDenied("integration commit differs from managed worktree HEAD")
        except GovernanceDenied:
            if worktree.exists():
                self.cleanup_worktree(worktree)
            raise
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
                        expected_ref=f"refs/heads/{branch}",
                    )
                ),
            }
        try:
            code, output = self._run(
                ("git", "merge", "--ff-only", commit_sha),
                expected_head=base_sha,
                expected_ref=expected_ref,
            )
        except GovernanceDenied as exc:
            try:
                self.rollback(
                    task_id,
                    worktree,
                    base_sha,
                    reason=f"G5 branch binding refused merge: {exc}",
                    known_heads=(base_sha, commit_sha),
                    expected_ref=expected_ref,
                )
            except GovernanceDenied:
                pass
            raise
        if code != 0:
            artifact = self.rollback(
                task_id,
                worktree,
                base_sha,
                reason=f"G5 fast-forward conflict: {output}",
                known_heads=(base_sha, commit_sha),
                expected_ref=f"refs/heads/{branch}",
            )
            return {"status": "rollback_completed", "artifact": str(artifact)}

        try:
            merged_branch = self.active_branch()
            merged_head = self.head_sha()
        except GovernanceDenied as exc:
            try:
                self.rollback(
                    task_id,
                    worktree,
                    base_sha,
                    reason=f"G5 merge state could not be read: {exc}",
                    known_heads=(base_sha, commit_sha),
                    expected_ref=expected_ref,
                )
            except GovernanceDenied:
                pass
            raise
        if merged_branch != branch or merged_head != commit_sha:
            try:
                self.rollback(
                    task_id,
                    worktree,
                    base_sha,
                    reason="G5 merge branch or HEAD changed after preflight",
                    known_heads=(base_sha, commit_sha),
                    expected_ref=expected_ref,
                )
            except GovernanceDenied:
                pass
            raise GovernanceDenied("G5 merge branch or HEAD changed after preflight")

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
                    expected_ref=f"refs/heads/{branch}",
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
