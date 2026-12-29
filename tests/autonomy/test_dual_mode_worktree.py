"""Tests for detached worktree isolation and atomic rollback."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from codex.autonomy.control_plane import GovernanceControlPlane, GovernanceDenied
from codex.autonomy.patch_engine import DeterministicPatchEngine
from codex.autonomy.worktree import WorktreeManager


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def _init_repo(repo: Path) -> str:
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(
        ".codex/worktrees/\n.codex/reports/autonomy/\n",
        encoding="utf-8",
    )
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    assert _git(repo, "add", ".gitignore").returncode == 0
    assert _git(repo, "add", "sample.txt").returncode == 0
    assert _git(repo, "commit", "-m", "initial").returncode == 0
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_dirty_checkout_is_refused(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    (repo / "sample.txt").write_text("dirty\n", encoding="utf-8")

    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    with pytest.raises(GovernanceDenied, match="dirty"):
        manager.prepare("dirty-task", base_sha=base)


def test_detached_worktree_commit_and_fast_forward(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    patch_engine = DeterministicPatchEngine(plane)

    worktree, branch, recorded_base = manager.prepare("ok-task", base_sha=base)
    assert branch == "main"
    assert recorded_base == base
    result = _git(worktree, "rev-parse", "--abbrev-ref", "HEAD")
    assert result.returncode == 0
    assert result.stdout.strip() == "HEAD"

    old = (worktree / "sample.txt").read_text(encoding="utf-8")
    patch = patch_engine.create_file_patch(
        "sample.txt",
        old,
        "two\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "ok-task")

    result = manager.integrate(
        "ok-task",
        worktree,
        commit_sha,
        base,
        smoke_check=lambda: True,
    )
    assert result["status"] == "integrated"
    assert (repo / "sample.txt").read_text(encoding="utf-8") == "two\n"


def test_post_integration_smoke_failure_rolls_back(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    patch_engine = DeterministicPatchEngine(plane)

    worktree, _branch, recorded_base = manager.prepare("rollback-task", base_sha=base)
    old = (worktree / "sample.txt").read_text(encoding="utf-8")
    patch = patch_engine.create_file_patch("sample.txt", old, "rolled-back\n")
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "rollback-task")

    result = manager.integrate(
        "rollback-task",
        worktree,
        commit_sha,
        recorded_base,
        smoke_check=lambda: False,
    )
    assert result["status"] == "rollback_completed"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base
    assert (repo / "sample.txt").read_text(encoding="utf-8") == "one\n"
    assert not worktree.exists()
    artifact = repo / ".codex" / "reports" / "autonomy" / "rollback-task.json"
    assert artifact.is_file()


def test_rollback_preserves_untracked_concurrent_file(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    patch_engine = DeterministicPatchEngine(plane)
    worktree, _branch, recorded_base = manager.prepare("preserve-task", base_sha=base)
    patch = patch_engine.create_file_patch(
        "sample.txt",
        (worktree / "sample.txt").read_text(encoding="utf-8"),
        "integrated\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "preserve-task")
    concurrent = repo / "concurrent.txt"

    def fail_smoke() -> bool:
        concurrent.write_text("preserve me\n", encoding="utf-8")
        return False

    result = manager.integrate(
        "preserve-task",
        worktree,
        commit_sha,
        recorded_base,
        smoke_check=fail_smoke,
    )
    assert result["status"] == "rollback_completed"
    assert concurrent.read_text(encoding="utf-8") == "preserve me\n"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base


def test_candidate_patch_cannot_create_symlink(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    patch_engine = DeterministicPatchEngine(plane)
    worktree, _branch, _recorded_base = manager.prepare("symlink-task", base_sha=base)
    patch = (
        "diff --git a/link b/link\n"
        "new file mode 120000\n"
        "--- /dev/null\n"
        "+++ b/link\n"
        "@@ -0,0 +1 @@\n"
        "+../sample.txt\n"
    )

    with pytest.raises(GovernanceDenied, match="symlink"):
        patch_engine.apply_candidate_diff(worktree, patch)
    assert not (worktree / "link").exists()
    manager.cleanup_worktree(worktree)


def test_failure_artifact_rejects_symlinked_reports_directory(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".codex").mkdir(exist_ok=True)
    (repo / ".codex" / "reports").symlink_to(outside, target_is_directory=True)
    manager = WorktreeManager(repo, control_plane=GovernanceControlPlane(repo))

    with pytest.raises(GovernanceDenied, match="symlink"):
        manager.preserve_failure_artifact("artifact-test", {"status": "failed"})
    assert not (outside / "autonomy" / "artifact-test.json").exists()


def test_commit_rejects_path_outside_managed_worktree_root(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manager = WorktreeManager(repo)

    with pytest.raises(GovernanceDenied, match="managed task root"):
        manager.commit_worktree(repo, "escape-task")


def test_requested_base_mismatch_is_refused(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    (repo / "other.txt").write_text("later\n", encoding="utf-8")
    _git(repo, "add", "other.txt")
    _git(repo, "commit", "-m", "advance")

    manager = WorktreeManager(repo)
    with pytest.raises(GovernanceDenied, match="differs"):
        manager.prepare("mismatch-task", base_sha=base)


def test_concurrent_active_commit_is_not_reset_by_rollback(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    patch_engine = DeterministicPatchEngine(plane)

    worktree, _branch, recorded_base = manager.prepare(
        "concurrent-task",
        base_sha=base,
    )
    old = (worktree / "sample.txt").read_text(encoding="utf-8")
    patch = patch_engine.create_file_patch("sample.txt", old, "worktree-change\n")
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "concurrent-task")

    (repo / "concurrent.txt").write_text("concurrent\n", encoding="utf-8")
    assert _git(repo, "add", "concurrent.txt").returncode == 0
    assert _git(repo, "commit", "-m", "concurrent").returncode == 0
    concurrent_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

    result = manager.integrate(
        "concurrent-task",
        worktree,
        commit_sha,
        recorded_base,
        smoke_check=lambda: True,
    )
    assert result["status"] == "rollback_completed"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == concurrent_sha
    assert not worktree.exists()
