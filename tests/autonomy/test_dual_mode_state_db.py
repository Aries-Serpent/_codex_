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

    db_path = repo / ".codex" / "brain.sqlite"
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
    assert consolidated["repair_patterns"] == 0

    retrieval = db.bounded_retrieval("repair", max_tokens=6000)
    assert retrieval["estimated_tokens"] <= 6000
    assert len(retrieval["episodic_matches"]) <= 3
    db.close()


def test_bounded_retrieval_applies_filters_before_limits(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    source = repo / "src"
    source.mkdir()
    for index in range(8):
        (source / f"a{index}.py").write_text(
            f"def shared_item_{index}():\n    return 'shared'\n",
            encoding="utf-8",
        )
    (source / "wanted.py").write_text(
        "def shared_wanted():\n    return 'shared target'\n",
        encoding="utf-8",
    )
    assert _git(repo, "add", "src").returncode == 0
    assert _git(repo, "commit", "-m", "filtered context").returncode == 0

    with UnifiedStateDB(repo, repo / ".codex" / "brain.sqlite") as db:
        db.reindex()
        retrieval = db.bounded_retrieval(
            "shared",
            max_tokens=6000,
            symbol_limit=1,
            fts_limit=1,
            paths=("src/wanted.py",),
            symbols=("shared_wanted",),
        )

    assert [row["file_path"] for row in retrieval["symbol_matches"]] == ["src/wanted.py"]
    assert [row["file_path"] for row in retrieval["fts_matches"]] == ["src/wanted.py"]


def test_state_db_migrates_legacy_fts_content_column(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    db_path = repo / ".codex" / "brain.sqlite"
    db_path.parent.mkdir()
    legacy = sqlite3.connect(db_path)
    legacy.executescript("""
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY,
            file_path TEXT NOT NULL,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            text TEXT NOT NULL,
            sha256 TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE fts_chunks USING fts5(
            content,
            file_path UNINDEXED,
            start_line UNINDEXED,
            end_line UNINDEXED,
            content='chunks',
            content_rowid='id'
        );
        INSERT INTO chunks VALUES (1, 'src/legacy.py', 1, 2, 'legacy target', 'sha');
        INSERT INTO fts_chunks(rowid, content, file_path, start_line, end_line)
        VALUES (1, 'legacy target', 'src/legacy.py', 1, 2);
    """)
    legacy.commit()
    legacy.close()

    with UnifiedStateDB(repo, db_path) as db:
        columns = {row["name"] for row in db.connection.execute("PRAGMA table_info(fts_chunks)")}
        assert "text" in columns
        retrieval = db.bounded_retrieval("legacy", max_tokens=6000)

    assert [row["file_path"] for row in retrieval["fts_matches"]] == ["src/legacy.py"]


def test_database_path_rejects_external_and_symlinked_locations(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(RuntimeError, match="inside .codex"):
        UnifiedStateDB(repo, tmp_path / "outside.sqlite")
    with pytest.raises(RuntimeError, match="inside .codex"):
        UnifiedStateDB(repo, repo / ".." / "outside.sqlite")
    with pytest.raises(RuntimeError, match="inside .codex"):
        UnifiedStateDB(repo, repo / ".git" / "probe.sqlite")
    with pytest.raises(RuntimeError, match="inside .codex"):
        UnifiedStateDB(repo, repo / "runtime.sqlite")

    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".codex").symlink_to(outside, target_is_directory=True)
    with pytest.raises(RuntimeError, match="symlink"):
        UnifiedStateDB(repo, repo / ".codex" / "explicit.sqlite")


def test_default_database_rejects_symlinked_runtime_directory(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".codex").symlink_to(outside, target_is_directory=True)

    with pytest.raises(RuntimeError, match="symlink"):
        UnifiedStateDB(repo)
    assert not (outside / "codex.sqlite").exists()


def test_changed_paths_preserve_git_filename_whitespace(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    filename = " leading and trailing.txt "
    (repo / filename).write_text("fixture\n", encoding="utf-8")

    db = UnifiedStateDB(repo)
    try:
        assert filename in db.changed_paths()
    finally:
        db.close()


def test_reindex_prunes_existing_row_when_file_becomes_oversized(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    target = repo / "oversized.py"
    target.write_text(
        "def unique_marker():\n    return 'indexed-before-growth'\n", encoding="utf-8"
    )

    db = UnifiedStateDB(repo)
    try:
        first = db.reindex()
        assert first["indexed"] >= 1
        assert db.connection.execute("SELECT 1 FROM files WHERE path='oversized.py'").fetchone()

        target.write_text("x" * (1024 * 1024 + 1), encoding="utf-8")
        second = db.reindex()
        assert second["removed"] >= 1
        assert (
            db.connection.execute("SELECT 1 FROM files WHERE path='oversized.py'").fetchone()
            is None
        )
        assert (
            db.connection.execute("SELECT 1 FROM chunks WHERE file_path='oversized.py'").fetchone()
            is None
        )
        assert (
            db.connection.execute(
                "SELECT 1 FROM fts_chunks WHERE fts_chunks MATCH '\"indexed-before-growth\"'"
            ).fetchone()
            is None
        )
    finally:
        db.close()


def test_reindex_honors_codexignore_and_runtime_session_denials(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    (repo / ".codexignore").write_text(
        ".codex/private/**\n",
        encoding="utf-8",
    )
    private_paths = (
        repo / ".codex" / "private" / "credentials.json",
        repo / ".codex" / "sessions" / "session.json",
        repo / ".codex" / "monitor" / "state.json",
        repo / ".codex" / "runtime" / "authority.json",
    )
    for path in private_paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"payload":"fixture"}\n', encoding="utf-8")
    public = repo / "public.txt"
    public.write_text("public fixture\n", encoding="utf-8")

    db = UnifiedStateDB(repo)
    try:
        db.connection.execute(
            "INSERT INTO files(path, sha256, size, mtime_ns, language, reindexed_at) VALUES (?, ?, ?, ?, ?, ?)",
            (".codex/sessions/stale.json", "stale", 1, 1, "json", "now"),
        )
        db.connection.commit()
        db.reindex()
        rows = {row["path"] for row in db.connection.execute("SELECT path FROM files")}
        assert "public.txt" in rows
        assert not any(path.startswith(".codex/") for path in rows)
        assert not any(
            row["path"] == ".codex/sessions/stale.json"
            for row in db.connection.execute("SELECT path FROM files")
        )
    finally:
        db.close()


def test_changed_paths_records_git_timeout_in_circuit(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    db = UnifiedStateDB(repo)

    monkeypatch.setattr(
        "codex.autonomy.state_db.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd=args[0] if args else "git", timeout=60)
        ),
    )

    with pytest.raises(RuntimeError, match="timed out"):
        db.changed_paths()
    assert db.control_plane.tool_failures == 1
    db.close()


def test_changed_paths_preserve_literal_backslash(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    filename = r"payload\safe.txt"
    (repo / filename).write_text("fixture\n", encoding="utf-8")

    db = UnifiedStateDB(repo)
    try:
        assert filename in db.changed_paths()
    finally:
        db.close()


def test_changed_paths_preserve_embedded_newlines(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    filename = "line\nbreak.txt"
    (repo / filename).write_text("fixture\n", encoding="utf-8")

    db = UnifiedStateDB(repo)
    try:
        assert filename in db.changed_paths()
    finally:
        db.close()


def test_reindex_git_failure_fails_closed(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "sample.py").write_text("def sample():\n    return True\n", encoding="utf-8")
    _git(repo, "add", "sample.py")
    _git(repo, "commit", "-m", "initial")

    db = UnifiedStateDB(repo, repo / ".codex" / "failure.sqlite")
    with pytest.raises(RuntimeError, match="state Git enumeration failed"):
        db.reindex(base="HEAD", head="missing-revision")
    db.close()


def test_full_reindex_prunes_deleted_files_and_supports_leases(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "delete.py").write_text("def delete():\n    return True\n", encoding="utf-8")
    _git(repo, "add", "delete.py")
    _git(repo, "commit", "-m", "initial")

    db = UnifiedStateDB(repo, repo / ".codex" / "leases.sqlite")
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
