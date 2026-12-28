"""Gate-chain unit coverage for G0-G5 evidence and rollback semantics."""

from __future__ import annotations

import subprocess
from pathlib import Path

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
