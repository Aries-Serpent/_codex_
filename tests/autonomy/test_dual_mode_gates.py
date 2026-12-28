"""Gate-chain unit coverage for G0-G5 evidence and rollback semantics."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from codex.autonomy.control_plane import GovernanceDenied
from codex.autonomy.gates import GateRunner


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_gate_zero_g4_and_g5_clean_smoke(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(
        ".codex/runs/\n.codex/codex.sqlite\n.codex/*.sqlite-wal\n.codex/*.sqlite-shm\n",
        encoding="utf-8",
    )
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "add", "sample.txt")
    _git(repo, "commit", "-m", "initial")

    with GateRunner(repo, task_id="gate-test") as runner:
        g0 = runner.g0_policy()
        g4 = runner.g4_security()
        g5 = runner.g5_integration(smoke_check=lambda: True)

    assert g0.passed
    assert g4.passed
    assert g5.passed
    assert g5.exit_code == 0


def test_gate_zero_rejects_invalid_revision_and_untracked_over_caps(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", "sample.txt")
    _git(repo, "commit", "-m", "initial")

    with GateRunner(repo, task_id="invalid-base", base_sha="not-a-commit") as runner:
        g0 = runner.g0_policy()
    assert not g0.passed
    assert "invalid base/head revision" in g0.detail

    (repo / "huge.txt").write_text(
        "".join(f"line-{index}\n" for index in range(1001)),
        encoding="utf-8",
    )
    with GateRunner(repo, task_id="line-cap") as runner:
        g0 = runner.g0_policy()
        assert "huge.txt" in g0.changed_files
    assert not g0.passed
    assert "changed-line limit exceeded" in g0.detail


def test_gate_zero_counts_staged_lines_when_base_is_supplied(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "sample.txt").write_text(
        "".join(f"line-{index}\n" for index in range(1001)),
        encoding="utf-8",
    )
    _git(repo, "add", "sample.txt")

    with GateRunner(repo, task_id="staged-cap", base_sha=base, head_sha=base) as runner:
        g0 = runner.g0_policy()

    assert not g0.passed
    assert "changed-line limit exceeded" in g0.detail


def test_gate_subprocess_environment_excludes_credentials(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CODEX_MASTER_KEY", "master-test")
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "copilot-test")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "private-test")

    with GateRunner(tmp_path, task_id="credential-scrub") as runner:
        environment = runner._offline_env()

    assert "CODEX_MASTER_KEY" not in environment
    assert "COPILOT_GITHUB_TOKEN" not in environment
    assert "GITHUB_APP_PRIVATE_KEY" not in environment


def test_gate_evidence_rejects_symlinked_runtime_directory(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    outside = tmp_path / "outside"
    outside.mkdir()

    with GateRunner(repo, task_id="evidence-symlink") as runner:
        (repo / ".codex" / "runs").symlink_to(outside, target_is_directory=True)
        with pytest.raises(GovernanceDenied, match="symlink"):
            runner.g0_policy()

    assert not (outside / "evidence-symlink" / "G0.json").exists()


def test_gate_four_rejects_invalid_lockfile(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "package-lock.json").write_text("{invalid", encoding="utf-8")
    _git(repo, "add", "package-lock.json")
    _git(repo, "commit", "-m", "lock")

    with GateRunner(repo, task_id="lockfile") as runner:
        runner.changed_files = ("package-lock.json",)
        g4 = runner.g4_security()
    assert not g4.passed
    assert "invalid JSON lockfile" in g4.detail
