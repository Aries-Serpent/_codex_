from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

from scripts.autonomous import codespace_session_guard as guard


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "--no-pager", *args], cwd=repo, check=True, capture_output=True)


def initialize_repo(repo: Path) -> None:
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test User")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    git(repo, "add", "README.md")
    git(repo, "commit", "-q", "-m", "seed")


def test_status_reports_v1_handoff_and_dirty_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    handoff_dir = tmp_path / ".codex"
    handoff_dir.mkdir()
    (handoff_dir / "session_handoff.json").write_text(
        json.dumps({"schema_version": 1, "branch": "0D_base_"}),
        encoding="utf-8",
    )
    (tmp_path / "work.txt").write_text("working\n", encoding="utf-8")

    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_dir / "session_handoff.json")
    monkeypatch.setattr(guard, "CONTINUATION_PATH", handoff_dir / "NEXT_CONTINUATION_PROMPT.md")

    runtime_dir = tmp_path / "runtime"
    report = guard.status_report(tmp_path, runtime_dir, refresh=False)

    assert report["branch"] is not None
    assert report["head"] is not None
    assert report["handoff"]["loaded"] is True
    assert report["handoff"]["schema_version"] == 1
    assert "work.txt" in report["worktree"]["created"]


def test_historical_handoff_is_not_loaded_as_current_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handoff_path = tmp_path / ".codex" / "session_handoff.json"
    handoff_path.parent.mkdir()
    handoff_path.write_text(
        json.dumps({"schema_version": 2, "artifact_state": "historical"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_path)

    handoff, error = guard.load_handoff()

    assert handoff is None
    assert error == "historical"


def test_write_handoff_creates_v2_and_continuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    handoff_dir = tmp_path / ".codex"
    handoff_dir.mkdir()
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_dir / "session_handoff.json")
    monkeypatch.setattr(guard, "CONTINUATION_PATH", handoff_dir / "NEXT_CONTINUATION_PROMPT.md")

    handoff = guard.write_handoff(
        tmp_path,
        checkpoint_id="cp_test",
        checkpoint_path=".codex/checkpoints/v1/test/checkpoint_cp_test.json.gz",
        active_issue=5854,
        active_pr=None,
        completed=["Implementation branch created"],
        pending=["Add startup reconciliation"],
        objective="Implement Codespace continuity",
    )

    assert handoff["schema_version"] == 2
    assert handoff["active_issue"] == 5854
    assert handoff["checkpoint"]["checkpoint_id"] == "cp_test"
    assert json.loads((handoff_dir / "session_handoff.json").read_text())["schema_version"] == 2

    prompt = (handoff_dir / "NEXT_CONTINUATION_PROMPT.md").read_text(encoding="utf-8")
    assert "## Next Continuation Prompt" in prompt
    assert "Issue #5854" in prompt
    assert "Add startup reconciliation" in prompt


def test_runtime_checkpoint_and_cold_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    handoff_dir = tmp_path / ".codex"
    handoff_dir.mkdir()
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_dir / "session_handoff.json")
    monkeypatch.setattr(guard, "CONTINUATION_PATH", handoff_dir / "NEXT_CONTINUATION_PROMPT.md")

    runtime_dir = tmp_path / "runtime"
    checkpoint = guard.create_checkpoint(
        tmp_path,
        runtime_dir,
        session_id="test-session",
        task="Implement continuity",
        completed=["Settings updated"],
        pending=["Run tests"],
        active_issue=5854,
        active_pr=None,
        checkpoint_in_repo=False,
    )

    assert checkpoint["created"] is True
    assert checkpoint["checkpoint_id"].startswith("cp_")

    resume = guard.resume_report(tmp_path, runtime_dir, checkpoint["checkpoint_id"])
    assert resume["resumed"] is True
    assert resume["mode"] == "checkpoint"


def test_checkpoint_defaults_to_runtime_only_storage() -> None:
    args = guard.parse_args(["checkpoint"])

    assert args.runtime_only is True


def test_checkpoint_rejects_secret_shaped_metadata(tmp_path: Path) -> None:
    initialize_repo(tmp_path)

    checkpoint = guard.create_checkpoint(
        tmp_path,
        tmp_path / "runtime",
        session_id="secret-metadata-test",
        task="token=ghp_1234567890abcdefghij123456789012",  # pragma: allowlist secret
        completed=[],
        pending=[],
        active_issue=None,
        active_pr=None,
        checkpoint_in_repo=False,
    )

    assert checkpoint["created"] is False
    assert checkpoint["reason"] == "secret_metadata_detected"


def test_select_resume_checkpoint_prefers_latest_over_stale_handoff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handoff_dir = tmp_path / ".codex"
    handoff_dir.mkdir()
    handoff_path = handoff_dir / "session_handoff.json"
    handoff_path.write_text(
        json.dumps({"checkpoint": {"checkpoint_id": "cp_old_handoff"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_path)
    monkeypatch.setattr(
        guard,
        "find_latest_checkpoint",
        lambda _repo, _runtime: {"checkpoint_id": "cp_live_latest"},
    )

    selected, latest, handoff_error = guard.select_resume_checkpoint_id(
        tmp_path,
        tmp_path / "runtime",
        None,
    )

    assert selected == "cp_live_latest"
    assert latest == {"checkpoint_id": "cp_live_latest"}
    assert handoff_error is None


def test_handoff_checkpoint_is_not_resume_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handoff_path = tmp_path / ".codex" / "session_handoff.json"
    handoff_path.parent.mkdir()
    handoff_path.write_text(
        json.dumps({"checkpoint": {"checkpoint_id": "cp_handoff_only"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_path)
    monkeypatch.setattr(guard, "find_latest_checkpoint", lambda *_args: None)

    selected, latest, error = guard.select_resume_checkpoint_id(
        tmp_path,
        tmp_path / "runtime",
        None,
    )

    assert selected is None
    assert latest is None
    assert error in {None, "handoff_not_authoritative"}


def test_resume_without_checkpoint_is_cold_bootstrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    handoff_dir = tmp_path / ".codex"
    handoff_dir.mkdir()
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_dir / "session_handoff.json")
    monkeypatch.setattr(guard, "CONTINUATION_PATH", handoff_dir / "NEXT_CONTINUATION_PROMPT.md")

    resume = guard.resume_report(tmp_path, tmp_path / "runtime", None)

    assert resume["resumed"] is False
    assert resume["mode"] == "cold_bootstrap"
    assert resume["reason"] == "no_verified_checkpoint"


def test_worktree_entries_decode_quoted_and_renamed_paths(tmp_path: Path) -> None:
    initialize_repo(tmp_path)
    spaced = tmp_path / "my config"
    spaced.mkdir()
    secret = spaced / ".env"
    secret.write_text("SECRET=value\n", encoding="utf-8")

    entries = guard.worktree_entries(tmp_path)

    assert "my config/.env" in entries["created"]


def test_worktree_entries_include_deleted_rename_path(tmp_path: Path) -> None:
    initialize_repo(tmp_path)
    old = tmp_path / "old.env"
    old.write_text("SECRET=value\n", encoding="utf-8")
    git(tmp_path, "add", "old.env")
    git(tmp_path, "commit", "-q", "-m", "add old env")
    git(tmp_path, "mv", "old.env", "new.txt")

    entries = guard.worktree_entries(tmp_path)

    assert "old.env" in entries["deleted"]
    assert "new.txt" in entries["created"]


def test_sensitive_bundle_paths_are_refused() -> None:
    assert guard.validate_bundle_paths(
        {
            "created": [".env", "config/private_key.pem", "secrets.txt"],
            "modified": [],
            "deleted": ["config/deleted_private_key.pem", ".env"],
        }
    ) == [
        ".env",
        "config/deleted_private_key.pem",
        "config/private_key.pem",
        "secrets.txt",
    ]


def test_bundle_sensitive_paths_include_runtime_caches_databases_and_models() -> None:
    for path in (
        ".venv/state.bin",
        "node_modules/pkg/file.js",
        ".cache/pip/wheel.whl",
        "models/model.gguf",
        "target/debug/binary",
        "runtime/session.sqlite",
        ".codex/checkpoints/checkpoint.json.gz",
    ):
        assert guard.is_sensitive_path(path), path


def test_conventional_ssh_private_keys_are_sensitive() -> None:
    for name in (
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "id_ed25519_sk",
        "id_ecdsa_sk",
    ):
        assert guard.is_sensitive_path(f".ssh/{name}")


def test_validate_bundle_paths_refuses_secret_content(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text(
        "token=ghp_1234567890abcdefghij123456789012\n",  # pragma: allowlist secret
        encoding="utf-8",
    )

    blocked = guard.validate_bundle_paths(
        {"created": ["notes.txt"], "modified": [], "deleted": []},
        tmp_path,
    )

    assert "secret_content:notes.txt" in blocked


def test_bundle_refuses_unknown_git_inventory(monkeypatch, tmp_path: Path) -> None:
    initialize_repo(tmp_path)
    original_git = guard.git

    def fail_status(repo: Path, *args: str):
        if args[:2] == ("status", "--porcelain=v1"):
            return subprocess.CompletedProcess([], 1, "", "forced status failure")
        return original_git(repo, *args)

    monkeypatch.setattr(guard, "git", fail_status)

    result = guard.create_bundle(tmp_path)

    assert result["created"] is False
    assert result["reason"] == "dirty_state_unknown"


def test_bundle_rejects_symlinks_and_outside_targets(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    outside.write_text("private target\n", encoding="utf-8")
    symlink = tmp_path / "notes.txt"
    symlink.symlink_to(outside)

    blocked = guard.validate_bundle_paths(
        {"created": ["notes.txt"], "modified": [], "deleted": []},
        tmp_path,
    )

    assert blocked == ["outside_repo:notes.txt"] or blocked == ["symlink:notes.txt"]


def test_repo_checkpoint_is_not_runtime_resume_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    handoff_dir = tmp_path / ".codex"
    handoff_dir.mkdir()
    monkeypatch.setattr(guard, "HANDOFF_PATH", handoff_dir / "session_handoff.json")
    monkeypatch.setattr(guard, "CONTINUATION_PATH", handoff_dir / "NEXT_CONTINUATION_PROMPT.md")
    monkeypatch.setattr(guard, "CHECKPOINT_ROOT", tmp_path / ".codex" / "checkpoints")

    checkpoint = guard.create_checkpoint(
        tmp_path,
        tmp_path / "runtime-empty",
        session_id="repo-fallback-test",
        task="Test repository fallback",
        completed=[],
        pending=[],
        active_issue=5857,
        active_pr=5857,
        checkpoint_in_repo=True,
    )
    assert checkpoint["created"] is True

    runtime_dir = tmp_path / "runtime-missing"
    resume = guard.resume_report(tmp_path, runtime_dir, checkpoint["checkpoint_id"])

    assert resume["resumed"] is False
    assert resume["mode"] == "cold_bootstrap"
    assert resume["reason"] == "checkpoint_not_restored"


def test_corrupt_checkpoint_is_not_reported_as_verified_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    runtime_dir = tmp_path / "runtime"
    checkpoint = guard.create_checkpoint(
        tmp_path,
        runtime_dir,
        session_id="corruption-test",
        task="Test corruption",
        completed=[],
        pending=[],
        active_issue=5857,
        active_pr=5857,
        checkpoint_in_repo=False,
    )
    assert checkpoint["created"] is True

    checkpoint_path = Path(checkpoint["path"])
    checkpoint_path.write_bytes(b"not a valid gzip checkpoint")
    monkeypatch.setattr(guard, "CONTINUATION_PATH", tmp_path / "NEXT_CONTINUATION_PROMPT.md")

    resume = guard.resume_report(tmp_path, runtime_dir, checkpoint["checkpoint_id"])

    assert resume["resumed"] is False
    assert resume["reason"] == "checkpoint_failed_validation"


def test_reindex_failure_has_missing_safe_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "session-store.db"
    store.write_bytes(b"")
    monkeypatch.setattr(guard, "find_local_session_store", lambda _repo: store)
    monkeypatch.setattr(
        guard.subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess([], 1, "", "reindex failed"),
    )

    result = guard.reindex_session_store(tmp_path, tmp_path / "runtime")

    assert result["reindexed"] is False
    assert result["reason"] == "reindex_failed"


def test_stop_owned_repository_processes_scopes_signals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.autonomous import codespace_readiness

    monkeypatch.setattr(
        codespace_readiness,
        "owned_processes",
        lambda _roots: [
            {"pid": 424242, "kind": "scripts/autonomous/mcp_server.py", "cwd": str(tmp_path)}
        ],
    )
    sent: list[tuple[int, int]] = []

    def fake_kill(pid: int, sig: int) -> None:
        sent.append((pid, sig))
        if sig == 0:
            raise ProcessLookupError

    monkeypatch.setattr(guard.os, "kill", fake_kill)

    report = guard.stop_owned_repository_processes(tmp_path)

    assert report["stopped"] == [{"pid": 424242, "kind": "scripts/autonomous/mcp_server.py"}]
    assert report["pending"] == []
    assert report["failed"] == []
    assert sent == [(424242, guard.signal.SIGTERM), (424242, 0)]


def test_stop_report_inventories_and_preserves_unpushed_work_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    initialize_repo(tmp_path)
    (tmp_path / "untracked.txt").write_text("keep\n", encoding="utf-8")
    monkeypatch.setattr(
        guard,
        "create_checkpoint",
        lambda *_args, **_kwargs: {
            "created": True,
            "checkpoint_id": "cp_stop",
            "path": "/runtime/checkpoint.json.gz",
        },
    )
    monkeypatch.setattr(
        guard,
        "release_inactive_task_leases",
        lambda *_args, **_kwargs: {
            "released": ["stale-task"],
            "unreleased": [],
        },
        raising=False,
    )
    monkeypatch.setattr(
        guard,
        "cleanup_managed_worktrees",
        lambda *_args, **_kwargs: {
            "worktree_paths": [str(tmp_path / ".codex" / "worktrees" / "task")],
            "cleaned": [],
            "blocked": [],
        },
        raising=False,
    )
    monkeypatch.setattr(
        guard,
        "stop_owned_repository_processes",
        lambda *_args, **_kwargs: {
            "stopped": [{"pid": 424242, "kind": "scripts/autonomous/mcp_server.py"}],
            "pending": [],
            "failed": [],
        },
        raising=False,
    )

    report = guard.stop_report(tmp_path, tmp_path / "runtime")

    assert report["branch"] is not None
    assert report["head"] is not None
    assert report["untracked_files"] == ["untracked.txt"]
    assert report["checkpoint"]["checkpoint_id"] == "cp_stop"
    assert report["leases"]["released"] == ["stale-task"]
    assert report["worktrees"]["worktree_paths"]
    assert report["processes"]["stopped"][0]["pid"] == 424242
    assert report["sensitive_path_blockers"] == []
    assert "unpushed work can be deleted" in report["deletion_warning"]


def test_stop_releases_stale_lease_but_preserves_live_owner(tmp_path: Path) -> None:
    database = tmp_path / ".codex" / "codex.sqlite"
    database.parent.mkdir()
    connection = sqlite3.connect(database)
    connection.executescript(
        "CREATE TABLE tasks (id TEXT PRIMARY KEY, state TEXT, lease_owner TEXT, lease_until TEXT, updated_at TEXT)"
    )
    connection.execute(
        "INSERT INTO tasks VALUES (?, ?, ?, ?, ?)",
        ("stale", "running", "codex-999999-deadbeef", "2099-01-01T00:00:00Z", ""),
    )
    connection.execute(
        "INSERT INTO tasks VALUES (?, ?, ?, ?, ?)",
        (
            "active",
            "running",
            f"codex-{os.getpid()}-cafebabe",
            "2099-01-01T00:00:00Z",
            "",
        ),
    )
    connection.commit()
    connection.close()

    report = guard.release_inactive_task_leases(tmp_path)

    assert report["released"] == ["stale"]
    assert [item["task_id"] for item in report["unreleased"]] == ["active"]


def test_stop_cleans_unleased_managed_worktree(tmp_path: Path) -> None:
    initialize_repo(tmp_path)
    worktree = tmp_path / ".codex" / "worktrees" / "stale-task"
    worktree.parent.mkdir(parents=True)
    git(tmp_path, "worktree", "add", "--detach", str(worktree), "HEAD")

    report = guard.cleanup_managed_worktrees(tmp_path, set())

    assert str(worktree) in report["worktree_paths"]
    assert str(worktree) in report["cleaned"]
    assert report["blocked"] == []
    assert not worktree.exists()


def test_closeout_propagates_required_operation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    monkeypatch.setattr(guard, "HANDOFF_PATH", tmp_path / ".codex" / "session_handoff.json")
    monkeypatch.setattr(
        guard, "CONTINUATION_PATH", tmp_path / ".codex" / "NEXT_CONTINUATION_PROMPT.md"
    )
    monkeypatch.setattr(
        guard,
        "create_checkpoint",
        lambda *_args, **_kwargs: {"created": False, "reason": "checkpoint_failed"},
    )

    exit_code = guard.main(
        [
            "closeout",
            "--no-bundle",
            "--no-reindex",
            "--runtime-dir",
            str(tmp_path / "runtime"),
        ]
    )

    assert exit_code == 1


def test_supported_and_unsupported_session_sync_settings_are_distinct() -> None:
    settings = (guard.ROOT / ".vscode" / "settings.json").read_text(encoding="utf-8")

    assert '"github.copilot.chat.localIndex.enabled": true' in settings
    assert "chat.sessionSync.enabled" not in settings
