"""Tests for detached worktree isolation and atomic rollback."""

from __future__ import annotations

import re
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


@pytest.mark.parametrize("expected_ref", ("HEAD", "--bad"))
def test_fresh_manager_integration_cleans_malformed_ref(tmp_path, expected_ref) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("malformed-ref", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "malformed-ref")

    with pytest.raises(GovernanceDenied):
        WorktreeManager(repo).integrate(
            "malformed-ref",
            worktree,
            commit_sha,
            base,
            expected_ref=expected_ref,
        )

    assert not worktree.exists()


def test_fresh_manager_integration_cleans_without_prepare_ref(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("fresh-integration", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "fresh-integration")
    fresh_manager = WorktreeManager(repo)

    with pytest.raises(GovernanceDenied, match="branch ref recorded at prepare time"):
        fresh_manager.integrate(
            "fresh-integration",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: True,
        )

    assert not worktree.exists()
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base


def test_integration_cleans_on_detached_active_checkout(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    patch_engine = DeterministicPatchEngine(GovernanceControlPlane(repo))
    worktree, _branch, _recorded_base = manager.prepare("detached-active", base_sha=base)
    patch = patch_engine.create_file_patch(
        "sample.txt",
        (worktree / "sample.txt").read_text(encoding="utf-8"),
        "two\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "detached-active")
    assert _git(repo, "switch", "--detach", base).returncode == 0

    with pytest.raises(GovernanceDenied, match="detached"):
        manager.integrate(
            "detached-active",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: True,
        )

    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "HEAD"
    assert not worktree.exists()


def test_integration_rejects_branch_switch_after_prepare(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    patch_engine = DeterministicPatchEngine(GovernanceControlPlane(repo))
    worktree, _branch, _recorded_base = manager.prepare("prepared-ref", base_sha=base)
    patch = patch_engine.create_file_patch(
        "sample.txt",
        (worktree / "sample.txt").read_text(encoding="utf-8"),
        "two\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "prepared-ref")
    assert _git(repo, "switch", "-c", "alternate", base).returncode == 0

    with pytest.raises(GovernanceDenied, match="recorded at prepare time"):
        manager.integrate(
            "prepared-ref",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: True,
        )

    assert _git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip() == "alternate"
    assert _git(repo, "rev-parse", "alternate").stdout.strip() == base
    assert _git(repo, "rev-parse", "main").stdout.strip() == base
    assert not worktree.exists()


@pytest.mark.parametrize("expected_ref", ("HEAD", "--bad"))
def test_fresh_manager_rollback_cleans_malformed_ref(tmp_path, expected_ref) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("malformed-rollback-ref", base_sha=base)

    with pytest.raises(GovernanceDenied):
        WorktreeManager(repo).rollback(
            "malformed-rollback-ref",
            worktree,
            base,
            reason="probe",
            expected_ref=expected_ref,
        )

    assert not worktree.exists()


def test_fresh_manager_rollback_requires_prepare_ref(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("fresh-rollback", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "fresh-rollback")
    assert _git(repo, "branch", "alternate", commit_sha).returncode == 0
    assert _git(repo, "switch", "alternate").returncode == 0
    fresh_manager = WorktreeManager(repo)

    with pytest.raises(GovernanceDenied, match="requires the branch ref"):
        fresh_manager.rollback(
            "fresh-rollback",
            worktree,
            base,
            reason="probe",
            known_heads=(commit_sha,),
        )

    assert _git(repo, "rev-parse", "alternate").stdout.strip() == commit_sha
    assert _git(repo, "rev-parse", "main").stdout.strip() == base
    assert not worktree.exists()


def test_rollback_ref_cannot_override_prepare_binding(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("rollback-override", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "rollback-override")
    assert _git(repo, "branch", "alternate", commit_sha).returncode == 0
    assert _git(repo, "switch", "alternate").returncode == 0

    with pytest.raises(GovernanceDenied, match="ref recorded at prepare time"):
        manager.rollback(
            "rollback-override",
            worktree,
            base,
            reason="probe",
            known_heads=(commit_sha,),
            expected_ref="refs/heads/alternate",
        )

    assert _git(repo, "rev-parse", "alternate").stdout.strip() == commit_sha
    assert _git(repo, "rev-parse", "main").stdout.strip() == base
    assert not worktree.exists()


def test_integration_ref_cannot_override_prepare_binding(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    patch_engine = DeterministicPatchEngine(GovernanceControlPlane(repo))
    worktree, _branch, _recorded_base = manager.prepare("override-ref", base_sha=base)
    patch = patch_engine.create_file_patch(
        "sample.txt",
        (worktree / "sample.txt").read_text(encoding="utf-8"),
        "two\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "override-ref")
    assert _git(repo, "switch", "-c", "alternate", base).returncode == 0

    with pytest.raises(GovernanceDenied, match="ref recorded at prepare time"):
        manager.integrate(
            "override-ref",
            worktree,
            commit_sha,
            base,
            expected_ref="refs/heads/alternate",
            smoke_check=lambda: True,
        )

    assert _git(repo, "rev-parse", "alternate").stdout.strip() == base
    assert _git(repo, "rev-parse", "main").stdout.strip() == base
    assert not worktree.exists()


def test_post_merge_head_read_failure_rolls_back(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    patch_engine = DeterministicPatchEngine(GovernanceControlPlane(repo))
    worktree, _branch, _recorded_base = manager.prepare("merge-read", base_sha=base)
    patch = patch_engine.create_file_patch(
        "sample.txt",
        (worktree / "sample.txt").read_text(encoding="utf-8"),
        "two\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "merge-read")
    original_run = manager._run
    original_head_sha = manager.head_sha
    merged = False
    failed_once = False

    def track_merge(command, **kwargs):
        nonlocal merged
        result = original_run(command, **kwargs)
        if command[:2] == ("git", "merge") and result[0] == 0:
            merged = True
        return result

    def fail_first_post_merge_head_read():
        nonlocal failed_once
        if merged and not failed_once:
            failed_once = True
            raise GovernanceDenied("forced post-merge HEAD read failure")
        return original_head_sha()

    monkeypatch.setattr(manager, "_run", track_merge)
    monkeypatch.setattr(manager, "head_sha", fail_first_post_merge_head_read)

    with pytest.raises(GovernanceDenied, match="forced post-merge"):
        manager.integrate(
            "merge-read",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: True,
        )

    assert failed_once
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base
    assert (repo / "sample.txt").read_text(encoding="utf-8") == "one\n"
    assert not worktree.exists()


def test_integration_binds_merge_to_original_branch(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    assert _git(repo, "branch", "alternate", base).returncode == 0
    manager = WorktreeManager(repo)
    patch_engine = DeterministicPatchEngine(GovernanceControlPlane(repo))
    worktree, _branch, _recorded_base = manager.prepare("branch-merge", base_sha=base)
    patch = patch_engine.create_file_patch(
        "sample.txt",
        (worktree / "sample.txt").read_text(encoding="utf-8"),
        "two\n",
    )
    patch_engine.apply_candidate_diff(worktree, patch.diff_text)
    commit_sha = manager.commit_worktree(worktree, "branch-merge")
    original_run = manager._run
    switched = False

    def switch_before_merge(command, **kwargs):
        nonlocal switched
        if not switched and command[:2] == ("git", "merge"):
            switched = True
            assert _git(repo, "switch", "alternate").returncode == 0
        return original_run(command, **kwargs)

    monkeypatch.setattr(manager, "_run", switch_before_merge)

    with pytest.raises(GovernanceDenied, match="active branch changed"):
        manager.integrate(
            "branch-merge",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: True,
        )

    assert switched
    assert _git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip() == "alternate"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base
    assert _git(repo, "rev-parse", "main").stdout.strip() == base
    assert not worktree.exists()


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


def test_rollback_preserves_untracked_path_that_collides_with_base(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    victim = repo / "victim.txt"
    victim.write_text("base content\n", encoding="utf-8")
    assert _git(repo, "add", "victim.txt").returncode == 0
    assert _git(repo, "commit", "-m", "add victim").returncode == 0
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("collision-task", base_sha=base)
    (worktree / "victim.txt").unlink()
    commit_sha = manager.commit_worktree(worktree, "collision-task")

    def failed_smoke() -> bool:
        victim.write_text("concurrent untracked\n", encoding="utf-8")
        return False

    result = manager.integrate(
        "collision-task",
        worktree,
        commit_sha,
        base,
        smoke_check=failed_smoke,
    )

    assert result["status"] == "rollback_completed"
    assert victim.read_text(encoding="utf-8") == "concurrent untracked\n"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha
    assert not worktree.exists()


def test_rollback_preserves_whitespace_prefixed_untracked_collision(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    tabbed = repo / "\tfirst.txt"
    spaced = repo / " victim.txt"
    tabbed.write_text("tabbed\n", encoding="utf-8")
    spaced.write_text("base content\n", encoding="utf-8")
    assert _git(repo, "add", "--", str(tabbed.relative_to(repo))).returncode == 0
    assert _git(repo, "add", "--", str(spaced.relative_to(repo))).returncode == 0
    assert _git(repo, "commit", "-m", "add whitespace paths").returncode == 0
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("whitespace-collision", base_sha=base)
    (worktree / " victim.txt").unlink()
    commit_sha = manager.commit_worktree(worktree, "whitespace-collision")

    def failed_smoke() -> bool:
        spaced.write_text("CONCURRENT\n", encoding="utf-8")
        return False

    result = manager.integrate(
        "whitespace-collision",
        worktree,
        commit_sha,
        base,
        smoke_check=failed_smoke,
    )

    assert result["status"] == "rollback_completed"
    assert spaced.read_text(encoding="utf-8") == "CONCURRENT\n"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha
    assert not worktree.exists()


def test_rollback_rejects_head_commit_added_at_reset(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("late-head", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "late-head")
    original_run = manager._run
    injected = False

    def inject_before_reset(command, **kwargs):
        nonlocal injected
        if not injected and command[:3] == ("git", "read-tree", "-m"):
            injected = True
            (repo / "concurrent.txt").write_text("concurrent\n", encoding="utf-8")
            assert _git(repo, "add", "concurrent.txt").returncode == 0
            assert _git(repo, "commit", "-m", "concurrent").returncode == 0
        return original_run(command, **kwargs)

    monkeypatch.setattr(manager, "_run", inject_before_reset)

    with pytest.raises(GovernanceDenied, match="active HEAD changed"):
        manager.integrate(
            "late-head",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: False,
        )

    assert injected
    assert (repo / "concurrent.txt").read_text(encoding="utf-8") == "concurrent\n"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() != base
    assert not worktree.exists()


@pytest.mark.parametrize("object_format", ("sha1", "sha256"))
def test_rollback_recovers_branch_switch_during_checkout(
    tmp_path, monkeypatch, object_format
) -> None:
    repo = tmp_path / "repo"
    if object_format == "sha1":
        base = _init_repo(repo)
    else:
        repo.mkdir()
        assert _git(repo, "init", "--object-format=sha256", "-b", "main").returncode == 0
        _git(repo, "config", "user.email", "tests@example.invalid")
        _git(repo, "config", "user.name", "Test")
        (repo / ".gitignore").write_text(
            ".codex/worktrees/\n.codex/reports/autonomy/\n",
            encoding="utf-8",
        )
        (repo / "sample.txt").write_text("one\n", encoding="utf-8")
        assert _git(repo, "add", ".gitignore", "sample.txt").returncode == 0
        assert _git(repo, "commit", "-m", "initial").returncode == 0
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert len(base) == (64 if object_format == "sha256" else 40)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("checkout-race", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "checkout-race")
    assert _git(repo, "branch", "checkout-race-branch", commit_sha).returncode == 0
    original_run = subprocess.run
    switched = False

    def switch_during_read_tree(command, **kwargs):
        nonlocal switched
        if (
            not switched
            and Path(command[0]).name == "git"
            and command[1:4]
            == (
                "read-tree",
                "-m",
                "-u",
            )
        ):
            switched = True
            assert (
                original_run(
                    ("git", "switch", "checkout-race-branch"),
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    check=False,
                ).returncode
                == 0
            )
        return original_run(command, **kwargs)

    monkeypatch.setattr("codex.autonomy.worktree.subprocess.run", switch_during_read_tree)

    with pytest.raises(GovernanceDenied, match="active branch changed|changed during rollback"):
        manager.integrate(
            "checkout-race",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: False,
        )

    assert switched
    assert _git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip() == ("checkout-race-branch")
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha
    assert (repo / "sample.txt").read_text(encoding="utf-8") == "task\n"
    assert not _git(repo, "status", "--porcelain").stdout.strip()
    assert not worktree.exists()


def test_rollback_rejects_branch_switch_during_smoke(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("branch-switch", base_sha=base)
    (worktree / "sample.txt").write_text("task\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "branch-switch")

    def switch_branch() -> bool:
        assert _git(repo, "switch", "-c", "concurrent-branch").returncode == 0
        return False

    with pytest.raises(GovernanceDenied, match="active branch changed"):
        manager.integrate(
            "branch-switch",
            worktree,
            commit_sha,
            base,
            smoke_check=switch_branch,
        )

    assert _git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip() == "concurrent-branch"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha
    assert not worktree.exists()


def test_rollback_recheck_resists_late_untracked_collision(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    victim = repo / "late-victim.txt"
    victim.write_text("base\n", encoding="utf-8")
    assert _git(repo, "add", "late-victim.txt").returncode == 0
    assert _git(repo, "commit", "-m", "add late victim").returncode == 0
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("late-collision", base_sha=base)
    (worktree / "late-victim.txt").unlink()
    commit_sha = manager.commit_worktree(worktree, "late-collision")
    original_run = manager._run
    injected = False

    def inject_before_reset(command, **kwargs):
        nonlocal injected
        if not injected and command[:3] == ("git", "read-tree", "-m"):
            injected = True
            victim.write_text("CONCURRENT\n", encoding="utf-8")
        return original_run(command, **kwargs)

    monkeypatch.setattr(manager, "_run", inject_before_reset)

    with pytest.raises(GovernanceDenied, match="rollback|untracked|prevented"):
        manager.integrate(
            "late-collision",
            worktree,
            commit_sha,
            base,
            smoke_check=lambda: False,
        )

    assert injected
    assert victim.read_text(encoding="utf-8") == "CONCURRENT\n"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha
    assert not worktree.exists()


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


def test_commit_rejects_direct_secret_worktree_mutation(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("secret-task", base_sha=base)
    (worktree / ".env").write_text("TOKEN=fixture\n", encoding="utf-8")

    with pytest.raises(GovernanceDenied, match="secret"):
        manager.commit_worktree(worktree, "secret-task")

    manager.cleanup_worktree(worktree)


def test_commit_rejects_direct_symlink_worktree_mutation(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("symlink-task", base_sha=base)
    outside = tmp_path / "outside.txt"
    outside.write_text("fixture\n", encoding="utf-8")
    (worktree / "outside-link").symlink_to(outside)

    with pytest.raises(GovernanceDenied, match="symlink"):
        manager.commit_worktree(worktree, "symlink-task")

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


def test_cleanup_preserves_tracked_cache_named_directories(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    tracked = repo / "build" / "tracked.txt"
    tracked.parent.mkdir()
    tracked.write_text("tracked\n", encoding="utf-8")
    _git(repo, "add", "build/tracked.txt")
    _git(repo, "commit", "-m", "track build")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("tracked-cache-name", base_sha=base)
    candidate = worktree / "build" / "tracked.txt"
    original_run = manager._run
    observed = False

    def observe(command, **kwargs):
        nonlocal observed
        if command[:4] == ("git", "worktree", "remove", "--force"):
            assert candidate.read_text(encoding="utf-8") == "tracked\n"
            observed = True
        return original_run(command, **kwargs)

    monkeypatch.setattr(manager, "_run", observe)
    manager.cleanup_worktree(worktree)

    assert observed
    assert tracked.read_text(encoding="utf-8") == "tracked\n"


def test_cleanup_remove_executes_validated_managed_target(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    managed, _branch, _recorded_base = manager.prepare("safe-target", base_sha=base)
    external = tmp_path / "external" / "safe-target"
    external.parent.mkdir()
    assert _git(repo, "worktree", "add", "--detach", str(external), base).returncode == 0
    child = external.parent / "child"
    child.mkdir()
    (repo / ".codex" / "worktrees" / "jump").symlink_to(child, target_is_directory=True)
    raw = repo / ".codex" / "worktrees" / "jump" / ".." / "safe-target"
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()

    code, _output = manager._run(
        ("git", "worktree", "remove", "--force", str(raw)),
        for_cleanup=True,
    )

    assert code == 0
    assert not managed.exists()
    assert external.exists()
    assert _git(repo, "worktree", "remove", "--force", str(external)).returncode == 0


def test_cleanup_bypass_rejects_unscoped_worktree_prune(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()

    with pytest.raises(GovernanceDenied, match="cleanup bypass"):
        manager._run(("git", "worktree", "prune"), for_cleanup=True)


def test_cleanup_bypass_rejects_active_checkout_clean(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    manager.prepare("active-clean-rejected", base_sha=base)
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()
    ignored = repo / "ignored.cache"
    ignored.write_text("preserve\n", encoding="utf-8")
    _git(repo, "check-ignore", "ignored.cache")

    with pytest.raises(GovernanceDenied, match="managed task root"):
        manager._run(
            ("git", "-C", str(repo), "clean", "-ffdX"),
            for_cleanup=True,
        )

    assert ignored.exists()


def test_cleanup_bypass_rejects_non_cleanup_git_commands(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    manager.prepare("bypass-rejected", base_sha=base)
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()

    with pytest.raises(GovernanceDenied, match="cleanup bypass"):
        manager._run(("git", "reset", "--hard", "HEAD"), for_cleanup=True)

    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base


def test_precheck_does_not_bypass_open_executor_circuit(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    worktree, branch, _recorded_base = manager.prepare("precheck-circuit", base_sha=base)
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()

    def forbidden_subprocess(*_args, **_kwargs):
        raise AssertionError("Git precheck subprocess bypassed the executor circuit")

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr("codex.autonomy.worktree.subprocess.run", forbidden_subprocess)
    try:
        with pytest.raises(GovernanceDenied, match="open"):
            manager._run(
                ("git", "symbolic-ref", "-q", "HEAD"),
                cwd=repo,
                expected_ref=f"refs/heads/{branch}",
            )
    finally:
        monkeypatch.undo()
        manager.cleanup_worktree(worktree)


def test_rollback_update_ref_failure_restores_active_checkout(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, recorded_base = manager.prepare("update-ref-failure", base_sha=base)
    (worktree / "sample.txt").write_text("two\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "update-ref-failure")
    original_run = manager._run
    injected = False

    def fail_rollback_update_ref(command, *args, **kwargs):
        nonlocal injected
        if (
            not injected
            and command[:2] == ("git", "update-ref")
            and "codex autonomy rollback" in command
        ):
            injected = True
            return 1, "forced update-ref failure"
        return original_run(command, *args, **kwargs)

    monkeypatch.setattr(manager, "_run", fail_rollback_update_ref)

    with pytest.raises(GovernanceDenied, match="forced update-ref failure"):
        manager.integrate(
            "update-ref-failure",
            worktree,
            commit_sha,
            recorded_base,
            smoke_check=lambda: False,
        )

    assert injected
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha
    assert (repo / "sample.txt").read_text(encoding="utf-8") == "two\n"
    assert not worktree.exists()


def test_cleanup_removes_managed_worktree_after_circuit_opens(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    plane = GovernanceControlPlane(repo)
    manager = WorktreeManager(repo, control_plane=plane)
    worktree, _branch, _recorded_base = manager.prepare("open-circuit", base_sha=base)
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()

    assert plane.executor_circuit.state == "open"
    manager.cleanup_worktree(worktree)

    assert not worktree.exists()
    assert plane.executor_circuit.state == "open"


def test_unregistered_directory_inside_managed_root_is_rejected(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    fake_worktree = repo / ".codex" / "worktrees" / "forged"
    fake_worktree.mkdir(parents=True)
    engine = DeterministicPatchEngine(GovernanceControlPlane(repo))

    with pytest.raises(GovernanceDenied, match="not registered"):
        engine.apply_candidate_diff(fake_worktree, "")


def test_commit_rechecks_checkout_filter_drivers(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("late-filter", base_sha=base)
    (worktree / "sample.txt").write_text("two\n", encoding="utf-8")
    assert _git(repo, "config", "filter.late.clean", "touch /tmp/should-not-run").returncode == 0

    with pytest.raises(GovernanceDenied, match="filter drivers"):
        manager.commit_worktree(worktree, "late-filter")
    assert not (tmp_path / "should-not-run").exists()
    manager.cleanup_worktree(worktree)


def test_commit_rechecks_worktree_specific_filter_config(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    assert _git(repo, "config", "extensions.worktreeConfig", "true").returncode == 0
    git_config = repo / ".git" / "config"
    git_config.write_text(
        re.sub(
            r"(?im)^(\s*worktreeconfig)\s*=\s*true\s*$",
            r"\1",
            git_config.read_text(encoding="utf-8"),
        ),
        encoding="utf-8",
    )
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("worktree-filter", base_sha=base)
    (worktree / "sample.txt").write_text("two\n", encoding="utf-8")
    assert _git(worktree, "config", "--worktree", "filter.late.clean", "cat").returncode == 0

    with pytest.raises(GovernanceDenied, match="filter drivers"):
        manager.commit_worktree(worktree, "worktree-filter")
    manager.cleanup_worktree(worktree)


def test_prepare_rejects_checkout_filter_drivers(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    marker = tmp_path / "smudge-ran"
    assert _git(repo, "config", "filter.malicious.smudge", f"touch {marker}").returncode == 0
    assert _git(repo, "config", "filter.malicious.clean", "cat").returncode == 0

    with pytest.raises(GovernanceDenied, match="filter drivers"):
        WorktreeManager(repo).prepare("filter-task", base_sha=base)
    assert not marker.exists()


def test_patch_rejects_path_outside_managed_worktree_root(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    engine = DeterministicPatchEngine(GovernanceControlPlane(repo))

    with pytest.raises(GovernanceDenied, match="managed task root"):
        engine.apply_candidate_diff(repo, "")


def test_prepare_rejects_symlinked_managed_root(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".codex").mkdir()
    (repo / ".codex" / "worktrees").symlink_to(outside, target_is_directory=True)

    with pytest.raises(GovernanceDenied, match="symlinks"):
        WorktreeManager(repo).prepare("symlink-root", base_sha=base)
    assert not any(outside.iterdir())


def test_commit_rejects_path_outside_managed_worktree_root(tmp_path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    manager = WorktreeManager(repo)

    with pytest.raises(GovernanceDenied, match="managed task root"):
        manager.commit_worktree(repo, "escape-task")


def test_integration_rejects_commit_other_than_worktree_head(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("wrong-head", base_sha=base)

    with pytest.raises(GovernanceDenied, match="managed worktree HEAD"):
        manager.integrate("wrong-head", worktree, "0" * 40, base)

    assert not worktree.exists()


def test_requested_base_mismatch_is_refused(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    (repo / "other.txt").write_text("later\n", encoding="utf-8")
    _git(repo, "add", "other.txt")
    _git(repo, "commit", "-m", "advance")

    manager = WorktreeManager(repo)
    with pytest.raises(GovernanceDenied, match="differs"):
        manager.prepare("mismatch-task", base_sha=base)


def test_rollback_preserves_separate_gitdir_with_trailing_space(tmp_path) -> None:
    repo = tmp_path / "repo"
    git_dir = tmp_path / "gitdir "
    init = subprocess.run(
        ("git", "init", "--separate-git-dir", str(git_dir), "-b", "main", str(repo)),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert init.returncode == 0, init.stderr
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("separate-gitdir", base_sha=base)
    merge_head = git_dir / "MERGE_HEAD"
    merge_head.write_text(f"{base}\n", encoding="utf-8")

    with pytest.raises(GovernanceDenied, match="concurrent merge"):
        manager.rollback(
            "separate-gitdir",
            worktree,
            base,
            reason="probe",
            known_heads=(base,),
        )

    assert merge_head.exists()
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == base
    assert not worktree.exists()


def test_rollback_preserves_linked_checkout_merge(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    linked = tmp_path / "linked"
    assert _git(repo, "worktree", "add", "-b", "linked-main", str(linked), base).returncode == 0
    manager = WorktreeManager(linked)
    worktree, _branch, _recorded_base = manager.prepare("linked-merge", base_sha=base)
    git_dir = Path(_git(linked, "rev-parse", "--git-dir").stdout.strip())
    if not git_dir.is_absolute():
        git_dir = linked / git_dir
    merge_head = git_dir / "MERGE_HEAD"
    merge_head.write_text(f"{base}\n", encoding="utf-8")

    with pytest.raises(GovernanceDenied, match="concurrent merge"):
        manager.rollback(
            "linked-merge",
            worktree,
            base,
            reason="probe",
            known_heads=(base,),
        )

    assert merge_head.exists()
    assert _git(linked, "rev-parse", "HEAD").stdout.strip() == base
    assert not worktree.exists()


def test_rollback_preserves_concurrent_primary_merge(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    (repo / "later.txt").write_text("later\n", encoding="utf-8")
    assert _git(repo, "add", "later.txt").returncode == 0
    assert _git(repo, "commit", "-m", "later").returncode == 0
    later = _git(repo, "rev-parse", "HEAD").stdout.strip()
    merge_head = repo / ".git" / "MERGE_HEAD"
    merge_head.write_text(f"{base}\n", encoding="utf-8")
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare(
        "merge-preservation",
        base_sha=later,
    )

    with pytest.raises(GovernanceDenied, match="concurrent merge"):
        manager.rollback(
            "merge-preservation",
            worktree,
            base,
            reason="probe",
            known_heads=(later,),
        )

    assert merge_head.exists()
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == later
    assert (repo / "later.txt").read_text(encoding="utf-8") == "later\n"
    assert not worktree.exists()


def test_rollback_rejects_unmanaged_worktree_before_live_mutation(tmp_path) -> None:
    repo = tmp_path / "repo"
    base = _init_repo(repo)
    (repo / "later.txt").write_text("later\n", encoding="utf-8")
    assert _git(repo, "add", "later.txt").returncode == 0
    assert _git(repo, "commit", "-m", "later").returncode == 0
    later = _git(repo, "rev-parse", "HEAD").stdout.strip()
    outside = tmp_path / "outside"
    outside.mkdir()
    manager = WorktreeManager(repo)

    with pytest.raises(GovernanceDenied, match="managed task root"):
        manager.rollback(
            "outside-rollback",
            outside,
            base,
            reason="probe",
            known_heads=(later,),
        )

    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == later
    assert (repo / "later.txt").read_text(encoding="utf-8") == "later\n"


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
