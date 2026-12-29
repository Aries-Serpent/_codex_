"""Unified SQLite state engine tests."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

import pytest

from codex.autonomy.state_db import UnifiedStateDB


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_unified_schema_reindex_and_bounded_retrieval(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "sample.py").write_text(
        "def repair(value):\n" "    return value\n",
        encoding="utf-8",
    )
    _git(repo, "add", "sample.py")
    _git(repo, "commit", "-m", "initial")

    db_path = tmp_path / "brain.sqlite"
    db = UnifiedStateDB(repo, db_path)
    result = db.reindex()
    assert result["indexed"] >= 1

    for table in (
        "files",
        "symbols",
        "edges",
        "chunks",
        "fts_chunks",
        "tasks",
        "runs",
        "episodes",
        "patterns",
    ):
        exists = db.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = ?", (table,)
        ).fetchone()
        assert exists is not None

    db.create_task("task-1", state="running", base_sha="deadbeef")
    db.record_run(
        run_id="run-1",
        task_id="task-1",
        gate="G2",
        passed=True,
        exit_code=0,
        evidence_path=".codex/runs/task-1/G2.json",
        changed_files=("sample.py",),
        hashes={"sha256": "abc"},
    )
    db.record_episode(
        episode_id="episode-1",
        task_id="task-1",
        traceback_signature="TypeError:bad",
        diff_hash="d" * 64,
        outcome="success",
        gate_verified=True,
        success=True,
        summary="repaired sample",
    )
    consolidated = db.consolidate_patterns()
    assert consolidated["repair_patterns"] == 1

    retrieval = db.bounded_retrieval("repair", max_tokens=6000)
    assert retrieval["estimated_tokens"] <= 6000
    assert len(retrieval["episodic_matches"]) <= 3
    db.close()


def test_default_database_rejects_symlinked_runtime_directory(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".codex").symlink_to(outside, target_is_directory=True)

    with pytest.raises(RuntimeError, match="symlink"):
        UnifiedStateDB(repo)
    assert not (outside / "codex.sqlite").exists()


def test_full_reindex_prunes_deleted_files_and_supports_leases(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "delete.py").write_text("def delete():\n    return True\n", encoding="utf-8")
    _git(repo, "add", "delete.py")
    _git(repo, "commit", "-m", "initial")

    db = UnifiedStateDB(repo, tmp_path / "leases.sqlite")
    db.reindex()
    assert db.connection.execute("SELECT 1 FROM files WHERE path='delete.py'").fetchone()

    (repo / "delete.py").unlink()
    db.reindex()
    assert db.connection.execute("SELECT 1 FROM files WHERE path='delete.py'").fetchone() is None

    assert db.acquire_task("task-lease", lease_owner="worker-a", lease_seconds=300)
    assert not db.acquire_task("task-lease", lease_owner="worker-b", lease_seconds=300)
    assert not db.release_task("task-lease", lease_owner="worker-b")
    assert db.release_task("task-lease", lease_owner="worker-a")
    assert db.acquire_task("task-lease", lease_owner="worker-b", lease_seconds=300)
    db.close()
