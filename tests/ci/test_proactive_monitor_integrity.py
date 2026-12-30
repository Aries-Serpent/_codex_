"""Offline evidence and side-effect boundaries for the proactive monitor."""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import stat
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/ci/proactive_ci_monitor.py"
spec = importlib.util.spec_from_file_location("proactive_ci_monitor_integrity", SCRIPT)
assert spec is not None and spec.loader is not None
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def denied(*args, **kwargs):
        pytest.fail("Real network access is forbidden in monitor fixtures")

    monkeypatch.setattr(monitor.urllib.request, "urlopen", denied)
    monkeypatch.setattr(monitor, "_CI_HEALTH_AVAILABLE", False)


def snapshot(status="passed", *, complete=True, name="lint"):
    return {"complete": complete, "checks": [{"name": name, "status": status}]}


def runtime_history_path(monkeypatch, tmp_path, name):
    monkeypatch.setattr(monitor, "REPO_ROOT", tmp_path.resolve())
    return tmp_path / ".codex" / "monitor" / name


@pytest.mark.parametrize("iterations", [0, -1, True, 1.5, "2"])
def test_positive_iterations_required(iterations):
    with pytest.raises(ValueError, match="positive integer"):
        monitor.monitor_until_converged(snapshot, max_iterations=iterations)


@pytest.mark.parametrize("status", ["missing", "info", "unknown", "failure", "queued"])
def test_nonpositive_evidence_never_converges(status):
    result = monitor.monitor_until_converged(
        lambda: snapshot(status), max_iterations=2, required_checks=["lint"]
    )
    assert not result["converged"]
    assert result["exit_code"] != 0
    assert result["iterations"] == 2


def test_missing_required_check_never_converges():
    result = monitor.monitor_until_converged(snapshot, required_checks=["lint", "tests"])
    assert not result["converged"]


@pytest.mark.parametrize("data", [{"complete": True, "checks": []}, snapshot(complete=False)])
def test_empty_or_incomplete_not_green(data):
    result = monitor.monitor_until_converged(lambda: data)
    assert not result["converged"]
    assert result["exit_code"] == 1


def test_reader_only_bounded_convergence(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Read-only convergence must not call GitHub or post comments")

    monkeypatch.setattr(monitor, "_gh", forbidden)
    monkeypatch.setattr(monitor, "_post_rescue_comment", forbidden)
    states = iter([snapshot("info"), snapshot("passed")])
    result = monitor.monitor_until_converged(
        lambda: next(states), max_iterations=3, required_checks=["lint"]
    )
    assert result["converged"]
    assert result["iterations"] == 2
    assert result["exit_code"] == 0
    assert result["read_only"]
    assert result["pending_integrations"] == ["maintained-health", "evolution", "local-fixer"]


def test_monitor_until_converged_persists_bounded_trend_history(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "monitor-trend-history.json")
    states = iter([snapshot("info"), snapshot("passed")])

    result = monitor.monitor_until_converged(
        lambda: next(states),
        max_iterations=3,
        required_checks=["lint"],
        history_path=history_path,
    )

    assert result["converged"] is True
    assert result["trend"]["observations"] == 2
    assert history_path.is_file()
    history = json.loads(history_path.read_text(encoding="utf-8"))
    assert history["observations"] == 2
    assert history["snapshots"][0]["iteration"] == 1
    assert history["snapshots"][1]["iteration"] == 2


def test_monitor_persists_chronological_iteration_offset(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "monitor-trend-history.json")
    states = iter([snapshot("passed")])

    monitor.monitor_until_converged(
        lambda: next(states),
        max_iterations=1,
        required_checks=["lint"],
        history_path=history_path,
    )
    states = iter([snapshot("passed")])
    monitor.monitor_until_converged(
        lambda: next(states),
        max_iterations=1,
        required_checks=["lint"],
        history_path=history_path,
    )

    history = json.loads(history_path.read_text(encoding="utf-8"))
    assert [item["iteration"] for item in history["snapshots"]] == [1, 2]


def test_history_path_rejects_outside_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "REPO_ROOT", tmp_path.resolve())

    with pytest.raises(ValueError, match=".codex/monitor"):
        monitor._persist_monitor_trend_history(tmp_path / "outside.json", [])


def test_history_path_rejects_symlinked_monitor_parent(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "REPO_ROOT", tmp_path.resolve())
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (codex_dir / "monitor").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="symlinks"):
        monitor._persist_proactive_history(
            codex_dir / "monitor" / "history.json",
            {"schema_version": 1, "observations": 0, "prs": {}},
        )

    assert not any(outside.iterdir())


@pytest.mark.parametrize("history_kind", ["proactive", "trend"])
def test_history_persistence_does_not_follow_predictable_temp_symlink(
    tmp_path, monkeypatch, history_kind
):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    history_path.parent.mkdir(parents=True)
    outside = tmp_path / "outside.json"
    outside.write_text("untouched\n", encoding="utf-8")
    predictable = history_path.with_name(f".{history_path.name}.{os.getpid()}.tmp")
    predictable.symlink_to(outside)

    if history_kind == "proactive":
        monitor._persist_proactive_history(
            history_path,
            {"schema_version": 1, "observations": 0, "prs": {}},
        )
    else:
        monitor._persist_monitor_trend_history(history_path, [])

    assert outside.read_text(encoding="utf-8") == "untouched\n"
    assert history_path.is_file()
    assert not history_path.is_symlink()


def test_history_persistence_rejects_parent_swap_after_validation(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    monitor_dir = history_path.parent
    monitor_dir.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    original_validate = monitor._validated_history_path
    swapped = False

    def swap_parent(path):
        nonlocal swapped
        validated = original_validate(path)
        if not swapped:
            monitor_dir.rename(tmp_path / "monitor-original")
            monitor_dir.symlink_to(outside, target_is_directory=True)
            swapped = True
        return validated

    monkeypatch.setattr(monitor, "_validated_history_path", swap_parent)

    with pytest.raises((OSError, RuntimeError), match="parent|symlink"):
        monitor._persist_proactive_history(
            history_path,
            {"schema_version": 1, "observations": 0, "prs": {}},
        )

    assert not any(outside.iterdir())


def test_history_persistence_rejects_post_creation_temp_swap(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    outside = tmp_path / "outside.json"
    outside.write_text("untouched\n", encoding="utf-8")
    original_rename = monitor.os.rename
    substituted = False

    def rename_with_symlink(source, destination, **kwargs):
        nonlocal substituted
        if not substituted:
            source_path = Path(source)
            if not source_path.is_absolute():
                source_path = history_path.parent / source_path
            source_path.unlink()
            source_path.symlink_to(outside)
            substituted = True
        return original_rename(source, destination, **kwargs)

    monkeypatch.setattr(monitor.os, "rename", rename_with_symlink)

    with pytest.raises(
        RuntimeError,
        match="changed before replace|changed during replace|changed after replace",
    ):
        monitor._persist_monitor_trend_history(history_path, [])

    assert substituted
    assert outside.read_text(encoding="utf-8") == "untouched\n"
    assert history_path.is_symlink()


def test_history_persistence_cleans_temp_after_early_write_failure(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    monkeypatch.setattr(
        monitor,
        "_write_all",
        lambda *_args: (_ for _ in ()).throw(OSError("synthetic write failure")),
    )

    with pytest.raises(OSError, match="synthetic write failure"):
        monitor._persist_monitor_trend_history(history_path, [])

    assert not list(history_path.parent.glob(".*.tmp"))


def test_history_persistence_preserves_temp_replacement_when_fstat_fails(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    original_fstat = monitor.os.fstat
    failed = False

    def fail_once(file_descriptor):
        nonlocal failed
        status = original_fstat(file_descriptor)
        temporaries = list(history_path.parent.glob(".*.tmp"))
        if not failed and stat.S_ISREG(status.st_mode) and temporaries:
            temporary = temporaries[0]
            temporary.unlink()
            temporary.write_text("newer replacement\n", encoding="utf-8")
            failed = True
            raise OSError("synthetic fstat failure")
        return status

    monkeypatch.setattr(monitor.os, "fstat", fail_once)

    with pytest.raises(OSError, match="synthetic fstat failure"):
        monitor._persist_monitor_trend_history(history_path, [])

    assert failed
    replacements = list(history_path.parent.glob(".*.tmp"))
    assert len(replacements) == 1
    assert replacements[0].read_text(encoding="utf-8") == "newer replacement\n"


def test_history_directories_are_owned_and_not_other_writable(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    history_path.parent.mkdir(parents=True)
    history_path.parent.parent.chmod(0o777)
    history_path.parent.chmod(0o777)

    monitor._persist_monitor_trend_history(history_path, [])

    for directory in (history_path.parent.parent, history_path.parent):
        status = directory.stat()
        assert status.st_uid == os.geteuid()
        assert stat.S_IMODE(status.st_mode) & 0o022 == 0


@pytest.mark.parametrize("swap_kind", ["final", "parent", "regular-replacement"])
def test_history_persistence_revalidates_after_directory_fsync(tmp_path, monkeypatch, swap_kind):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "outside.json"
    outside_file.write_text("untouched\n", encoding="utf-8")
    original_fsync = monitor.os.fsync
    swapped = False

    def swap_during_fsync(file_descriptor):
        nonlocal swapped
        if not swapped and stat.S_ISDIR(monitor.os.fstat(file_descriptor).st_mode):
            if swap_kind == "final":
                history_path.unlink()
                history_path.symlink_to(outside_file)
            elif swap_kind == "regular-replacement":
                history_path.unlink()
                history_path.write_text("newer replacement\n", encoding="utf-8")
            else:
                history_path.parent.rename(tmp_path / "monitor-original")
                history_path.parent.symlink_to(outside, target_is_directory=True)
            swapped = True
        return original_fsync(file_descriptor)

    monkeypatch.setattr(monitor.os, "fsync", swap_during_fsync)

    with pytest.raises(RuntimeError, match="changed after replace|parent changed"):
        monitor._persist_monitor_trend_history(history_path, [])

    assert swapped
    assert outside_file.read_text(encoding="utf-8") == "untouched\n"
    if swap_kind == "regular-replacement":
        assert history_path.read_text(encoding="utf-8") == "newer replacement\n"


def test_history_cleanup_failure_still_closes_descriptors(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    original_open = monitor.os.open
    original_close = monitor.os.close
    active: set[int] = set()

    def tracked_open(*args, **kwargs):
        descriptor = original_open(*args, **kwargs)
        active.add(descriptor)
        return descriptor

    def tracked_close(descriptor):
        original_close(descriptor)
        active.discard(descriptor)

    monkeypatch.setattr(monitor.os, "open", tracked_open)
    monkeypatch.setattr(monitor.os, "close", tracked_close)
    monkeypatch.setattr(
        monitor,
        "_write_all",
        lambda *_args: (_ for _ in ()).throw(OSError("synthetic write failure")),
    )
    monkeypatch.setattr(
        monitor.os,
        "unlink",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("synthetic unlink failure")),
    )

    with pytest.raises(OSError, match="synthetic write failure"):
        monitor._persist_monitor_trend_history(history_path, [])

    assert not active


def test_history_parent_traversal_closes_unadopted_child(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "history.json")
    original_open = monitor.os.open
    original_close = monitor.os.close
    descriptors: dict[int, str] = {}
    active: set[int] = set()
    failed = False

    def tracked_open(path, *args, **kwargs):
        descriptor = original_open(path, *args, **kwargs)
        descriptors[descriptor] = str(path)
        active.add(descriptor)
        return descriptor

    def fail_once_closing_monitor_parent(descriptor):
        nonlocal failed
        if not failed and descriptors.get(descriptor) == ".codex":
            failed = True
            raise OSError("synthetic transition close failure")
        original_close(descriptor)
        active.discard(descriptor)

    monkeypatch.setattr(monitor.os, "open", tracked_open)
    monkeypatch.setattr(monitor.os, "close", fail_once_closing_monitor_parent)

    with pytest.raises((OSError, RuntimeError), match="transition close|parent"):
        monitor._persist_monitor_trend_history(history_path, [])

    assert failed
    monitor_descriptors = {
        descriptor for descriptor, label in descriptors.items() if label == "monitor"
    }
    assert not (monitor_descriptors & active)


def test_history_retains_complete_replacement_on_directory_fsync_failure(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "trend-history.json")
    original_fsync = monitor.os.fsync

    def fail_directory_fsync(file_descriptor):
        if stat.S_ISDIR(monitor.os.fstat(file_descriptor).st_mode):
            raise OSError("synthetic directory fsync failure")
        return original_fsync(file_descriptor)

    monkeypatch.setattr(monitor.os, "fsync", fail_directory_fsync)

    with pytest.raises(OSError, match="synthetic directory fsync failure"):
        monitor._persist_monitor_trend_history(history_path, [])

    persisted = monitor._load_monitor_trend_history(history_path)
    assert persisted["observations"] == 0
    assert persisted["snapshots"] == []


def test_reader_denial_is_explicit_nonzero():
    def reader():
        raise urllib.error.HTTPError("fixture", 403, "Forbidden", {}, None)

    result = monitor.monitor_until_converged(reader, max_iterations=3)
    assert result["exit_code"] == 1
    assert result["iterations"] == 1
    assert result["errors"] == ["Reader failed: HTTP 403"]


@pytest.mark.parametrize("file_kind", ["fifo", "writable"])
def test_history_load_rejects_hostile_file_types(tmp_path, monkeypatch, file_kind):
    history_path = runtime_history_path(monkeypatch, tmp_path, "hostile.json")
    history_path.parent.mkdir(parents=True)
    if file_kind == "fifo":
        os.mkfifo(history_path)
    else:
        history_path.write_text(
            json.dumps({"schema_version": 1, "observations": 0, "prs": {}}),
            encoding="utf-8",
        )
        history_path.chmod(0o666)

    with pytest.raises(RuntimeError, match="regular file|writable"):
        monitor._load_proactive_history(history_path)


@pytest.mark.parametrize("history_kind", ["proactive", "trend"])
def test_history_load_rejects_parent_swap_after_open(tmp_path, monkeypatch, history_kind):
    history_path = runtime_history_path(monkeypatch, tmp_path, f"{history_kind}.json")
    history_path.parent.mkdir(parents=True)
    if history_kind == "proactive":
        original_payload = {"schema_version": 1, "observations": 0, "prs": {}}
        loader = monitor._load_proactive_history
    else:
        original_payload = {"observations": 0, "snapshots": []}
        loader = monitor._load_monitor_trend_history
    history_path.write_text(json.dumps(original_payload), encoding="utf-8")
    history_path.chmod(0o600)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / history_path.name).write_text(
        json.dumps({"schema_version": 999, "prs": {"external": {}}}),
        encoding="utf-8",
    )
    original_open_parent = monitor._open_history_parent
    swapped = False

    def open_then_swap(path, **kwargs):
        nonlocal swapped
        parent_fd = original_open_parent(path, **kwargs)
        if not swapped:
            history_path.parent.rename(tmp_path / f"{history_kind}-original")
            history_path.parent.symlink_to(outside, target_is_directory=True)
            swapped = True
        return parent_fd

    monkeypatch.setattr(monitor, "_open_history_parent", open_then_swap)

    with pytest.raises(RuntimeError, match="parent changed"):
        loader(history_path)

    assert swapped


def test_monitor_reports_runtime_history_read_failure(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "trend-history.json")
    monkeypatch.setattr(
        monitor,
        "_load_monitor_trend_history",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("security read failure")),
    )

    result = monitor.monitor_until_converged(
        lambda: snapshot("passed"),
        history_path=history_path,
    )

    assert result["exit_code"] == 1
    assert result["errors"] == ["security read failure"]


def test_monitor_reports_runtime_history_write_failure(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "trend-history.json")
    monkeypatch.setattr(
        monitor,
        "_persist_monitor_trend_history",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("security write failure")),
    )

    result = monitor.monitor_until_converged(
        lambda: snapshot("passed"),
        history_path=history_path,
    )

    assert result["exit_code"] == 1
    assert result["errors"] == ["Trend history write failed: RuntimeError"]


@pytest.fixture
def api(monkeypatch):
    pr = {"number": 7, "head": {"sha": "fixture-sha"}}
    run = {"id": 12, "name": "ModuleNotFoundError", "conclusion": "failure"}
    requests = []

    def reader(path, token, method="GET", body=None):
        requests.append((path, method))
        if method == "POST":
            return {"id": 10}
        if "/pulls?" in path:
            return [pr]
        if "/jobs?" in path:
            return {"jobs": []}
        if "/actions/runs?" in path:
            return {"workflow_runs": [run], "total_count": 1}
        if "/comments?" in path:
            return []
        raise AssertionError(path)

    monkeypatch.setattr(monitor, "_gh", reader)
    return reader, requests


def test_dry_run_counts_plans_not_posts(api):
    _, requests = api
    result = monitor.scan("fixture/repo", "fixture", True, 24)
    assert result["complete"]
    assert result["escalated"] == 0
    assert result["planned"] == 1
    assert result["details"][0]["action"] == "dry-run"
    assert all(method == "GET" for _, method in requests)


def test_proactive_history_merges_stale_invocation_updates(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    first = {
        "schema_version": 1,
        "observations": 1,
        "prs": {
            "1": {
                "history": [
                    {
                        "pattern_id": "RP-1",
                        "category": "code-fix-required",
                        "confidence": 0.9,
                    }
                ],
                "observations": 1,
                "last_updated_at": "2026-12-30T00:00:01Z",
            }
        },
    }
    stale_second = {
        "schema_version": 1,
        "observations": 1,
        "prs": {
            "2": {
                "history": [
                    {
                        "pattern_id": "RP-2",
                        "category": "code-fix-required",
                        "confidence": 0.8,
                    }
                ],
                "observations": 1,
                "last_updated_at": "2026-12-30T00:00:02Z",
            }
        },
    }

    monitor._persist_proactive_history(history_path, first)
    merged = monitor._persist_proactive_history(history_path, stale_second)

    assert set(merged["prs"]) == {"1", "2"}
    assert set(monitor._load_proactive_history(history_path)["prs"]) == {"1", "2"}


def test_proactive_history_keeps_newer_same_pr_window(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    monkeypatch.setattr(monitor, "_HISTORY_MAX_OBSERVATIONS", 3)

    def history(entries):
        return {
            "schema_version": 1,
            "observations": len(entries),
            "prs": {
                "7": {
                    "history": [
                        {
                            "pattern_id": f"RP-{entry}",
                            "category": "code-fix-required",
                            "confidence": 0.9,
                            "timestamp": f"2026-12-30T00:00:0{entry}Z",
                            "run_id": entry,
                        }
                        for entry in entries
                    ],
                    "observations": len(entries),
                    "last_updated_at": "2026-12-30T00:00:06Z",
                }
            },
        }

    monitor._persist_proactive_history(history_path, history([4, 5, 6]))
    merged = monitor._persist_proactive_history(history_path, history([1, 2, 3]))

    assert [item["pattern_id"] for item in merged["prs"]["7"]["history"]] == [
        "RP-4",
        "RP-5",
        "RP-6",
    ]


def test_history_lock_rejects_other_writable_existing_file(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    history_path.parent.mkdir(parents=True)
    lock_path = history_path.parent / f".{history_path.name}.lock"
    lock_path.write_text("", encoding="utf-8")
    lock_path.chmod(0o666)

    with pytest.raises(RuntimeError, match="lock.*writable"):
        monitor._persist_proactive_history(
            history_path,
            {"schema_version": 1, "observations": 0, "prs": {}},
        )


def test_history_lock_acquisition_is_nonblocking(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    history_path.parent.mkdir(parents=True)
    lock_path = history_path.parent / f".{history_path.name}.lock"
    lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    os.fchmod(lock_fd, 0o600)
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(RuntimeError, match="lock is busy"):
            monitor._persist_proactive_history(
                history_path,
                {"schema_version": 1, "observations": 0, "prs": {}},
            )
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def test_history_transaction_retries_replaced_lock_and_newer_destination(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    base = {
        "schema_version": 1,
        "observations": 1,
        "prs": {
            "1": {
                "history": [
                    {
                        "pattern_id": "RP-1",
                        "category": "code-fix-required",
                        "confidence": 0.9,
                    }
                ],
                "observations": 1,
                "last_updated_at": "2026-12-30T00:00:01Z",
            }
        },
    }
    monitor._persist_proactive_history(history_path, base)
    newer = {
        "schema_version": 1,
        "observations": 2,
        "prs": {
            **base["prs"],
            "2": {
                "history": [
                    {
                        "pattern_id": "RP-2",
                        "category": "code-fix-required",
                        "confidence": 0.8,
                    }
                ],
                "observations": 1,
                "last_updated_at": "2026-12-30T00:00:02Z",
            },
        },
    }
    incoming = {
        "schema_version": 1,
        "observations": 1,
        "prs": {
            "3": {
                "history": [
                    {
                        "pattern_id": "RP-3",
                        "category": "code-fix-required",
                        "confidence": 0.7,
                    }
                ],
                "observations": 1,
                "last_updated_at": "2026-12-30T00:00:03Z",
            }
        },
    }
    original_load = monitor._load_proactive_history
    replaced = False

    def replace_lock_then_load(path, parent_fd=None):
        nonlocal replaced
        if not replaced:
            lock_path = history_path.parent / f".{history_path.name}.lock"
            lock_path.unlink()
            replacement_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            os.fchmod(replacement_fd, 0o600)
            os.close(replacement_fd)
            monitor._atomic_write_history(history_path, newer)
            replaced = True
        return original_load(path, parent_fd)

    monkeypatch.setattr(monitor, "_load_proactive_history", replace_lock_then_load)
    merged = monitor._persist_proactive_history(history_path, incoming)

    assert replaced
    assert set(merged["prs"]) == {"1", "2", "3"}


def test_history_transaction_reuses_locked_parent_descriptor(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    original_open_parent = monitor._open_history_parent
    calls = 0

    def count_open(path, **kwargs):
        nonlocal calls
        calls += 1
        return original_open_parent(path, **kwargs)

    monkeypatch.setattr(monitor, "_open_history_parent", count_open)
    monitor._persist_proactive_history(
        history_path,
        {"schema_version": 1, "observations": 0, "prs": {}},
    )

    assert calls == 1


def test_trend_history_merges_stale_invocation_updates(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "trend-history.json")
    first = {
        "iteration": 1,
        "timestamp": "2026-12-30T00:00:01Z",
        "complete": True,
        "required_checks": ["lint"],
        "check_statuses": {"lint": "passed"},
        "converged": False,
    }
    stale_second = {
        **first,
        "timestamp": "2026-12-30T00:00:02Z",
        "converged": True,
    }

    monitor._persist_monitor_trend_history(history_path, [first])
    merged = monitor._persist_monitor_trend_history(history_path, [stale_second])

    assert len(merged["snapshots"]) == 2
    assert [item["iteration"] for item in merged["snapshots"]] == [1, 2]
    assert len(monitor._load_monitor_trend_history(history_path)["snapshots"]) == 2


def test_proactive_history_enforces_global_byte_budget(tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    monkeypatch.setattr(monitor, "_HISTORY_MAX_BYTES", 1024)
    prs = {
        str(index): {
            "history": [
                {
                    "pattern_id": f"RP-{index}",
                    "category": "code-fix-required",
                    "confidence": 0.9,
                    "payload": "x" * 400,
                }
            ],
            "observations": 1,
            "last_updated_at": f"2026-12-30T00:00:0{index}Z",
        }
        for index in range(5)
    }

    persisted = monitor._persist_proactive_history(
        history_path,
        {"schema_version": 1, "observations": 5, "prs": prs},
    )

    assert history_path.stat().st_size <= 1024
    assert persisted == monitor._load_proactive_history(history_path)


def test_scan_reports_runtime_history_read_failure(api, tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    monkeypatch.setattr(
        monitor,
        "_load_proactive_history",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("security read failure")),
    )

    result = monitor.scan("fixture/repo", "fixture", True, 24, history_path=history_path)

    assert result["complete"] is False
    assert result["errors"] == ["security read failure"]


def test_scan_reports_runtime_history_write_failure(api, tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    monkeypatch.setattr(
        monitor,
        "_persist_proactive_history",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("security write failure")),
    )

    result = monitor.scan("fixture/repo", "fixture", True, 24, history_path=history_path)

    assert result["complete"] is False
    assert result["errors"] == ["PR #7 trend history write failed: RuntimeError"]
    assert result["details"][0]["action"] == "history-write-failed"


def test_scan_persists_pr_history_across_invocations(api, tmp_path, monkeypatch):
    history_path = runtime_history_path(monkeypatch, tmp_path, "proactive-ci-history.json")
    observed_histories = []

    def classify(log_text, history=None):
        observed_histories.append(list(history or []))
        return {
            "id": "RP-TEST",
            "category": "code-fix-required",
            "confidence": 0.9,
            "fix": "Inspect fixture failure.",
        }

    monkeypatch.setattr(monitor, "_classify", classify)

    first = monitor.scan("fixture/repo", "fixture", True, 24, history_path=history_path)
    second = monitor.scan("fixture/repo", "fixture", True, 24, history_path=history_path)

    assert first["complete"] is True
    assert second["complete"] is True
    assert observed_histories[1][0]["pattern_id"] == "RP-TEST"
    assert observed_histories[1][0]["category"] == "code-fix-required"
    assert observed_histories[1][0]["confidence"] == 0.9
    payload = json.loads(history_path.read_text(encoding="utf-8"))
    assert payload["prs"]["7"]["observations"] == 2
    first = payload["prs"]["7"]["history"][0]
    assert first["sha"] == "fixture-sha"
    assert first["run_id"] == 12
    assert first["timestamp"]


@pytest.mark.parametrize("post_fails", [False, True])
def test_only_successful_post_counts_as_escalated(api, monkeypatch, post_fails):
    reader, _ = api

    def replacement(path, token, method="GET", body=None):
        if method == "POST" and post_fails:
            raise urllib.error.HTTPError("fixture", 403, "Forbidden", {}, None)
        return reader(path, token, method, body)

    monkeypatch.setattr(monitor, "_gh", replacement)
    result = monitor.scan("fixture/repo", "fixture", False, 24)
    assert result["escalated"] == int(not post_fails)
    assert result["complete"] is not post_fails
    assert result["details"][0]["action"] == ("post-failed" if post_fails else "escalated")


@pytest.mark.parametrize("denied_endpoint", ["/pulls", "/actions/runs?", "/jobs?", "/comments?"])
def test_denied_reads_are_incomplete_and_do_not_post(api, monkeypatch, denied_endpoint):
    reader, requests = api

    def replacement(path, token, method="GET", body=None):
        if denied_endpoint in path:
            raise urllib.error.HTTPError("fixture", 403, "Forbidden", {}, None)
        return reader(path, token, method, body)

    monkeypatch.setattr(monitor, "_gh", replacement)
    result = monitor.scan("fixture/repo", "fixture", False, 24)
    assert not result["complete"]
    assert result["exit_code"] == 1
    assert result["errors"]
    assert "HTTP 403" in result["errors"][0]
    assert result["escalated"] == 0
    assert all(method == "GET" for _, method in requests)


def test_comments_second_page_prevents_duplicate(monkeypatch):
    paths = []

    def reader(path, token):
        paths.append(path)
        if path.endswith("page=1"):
            return [{"body": "unrelated"} for _ in range(100)]
        return [{"body": "<!-- proactive-ci-monitor:fixture-sha:12 -->"}]

    monkeypatch.setattr(monitor, "_gh", reader)
    assert monitor._existing_rescue_comment("fixture/repo", 7, "fixture-sha", 12, "fixture")
    assert len(paths) == 2


def test_workflow_run_pagination(monkeypatch):
    def reader(path, token):
        if path.endswith("page=1"):
            return {"workflow_runs": [{"id": i} for i in range(50)], "total_count": 51}
        return {"workflow_runs": [{"id": 50}], "total_count": 51}

    monkeypatch.setattr(monitor, "_gh", reader)
    assert len(monitor._latest_runs_for_sha("fixture/repo", "sha", "fixture")) == 51


@pytest.mark.parametrize(
    "response",
    [{"workflow_runs": [], "total_count": 2}, {"workflow_runs": None}],
)
def test_incomplete_pagination_rejected(monkeypatch, response):
    monkeypatch.setattr(monitor, "_gh", lambda *args: response)
    with pytest.raises(ValueError):
        monitor._latest_runs_for_sha("fixture/repo", "sha", "fixture")


def test_denial_on_later_page_is_not_partial_success(api, monkeypatch):
    reader, requests = api

    def replacement(path, token, method="GET", body=None):
        if "/actions/runs?" in path:
            if path.endswith("page=2"):
                raise urllib.error.HTTPError("fixture", 403, "Forbidden", {}, None)
            return {"workflow_runs": [{"id": i} for i in range(50)], "total_count": 51}
        return reader(path, token, method, body)

    monkeypatch.setattr(monitor, "_gh", replacement)
    result = monitor.scan("fixture/repo", "fixture", False, 24)
    assert not result["complete"]
    assert result["exit_code"] == 1
    assert result["errors"] == ["PR #7 runs: HTTP 403"]
    assert all(method == "GET" for _, method in requests)


def test_pagination_budget_exhaustion_is_explicit(monkeypatch):
    monkeypatch.setattr(monitor, "_gh", lambda *args: [{"body": ""}] * 100)
    with pytest.raises(ValueError, match="Pagination limit reached"):
        monitor._existing_rescue_comment("fixture/repo", 7, "sha", 12, "fixture")


def test_target_pr_denied_read_is_incomplete(api, monkeypatch):
    def denied(*args, **kwargs):
        raise urllib.error.HTTPError("fixture", 403, "Forbidden", {}, None)

    monkeypatch.setattr(monitor, "_gh", denied)
    result = monitor.scan("fixture/repo", "fixture", True, 24, target_pr=7)
    assert not result["complete"]
    assert result["exit_code"] == 1
    assert result["errors"] == ["PR #7: HTTP 403"]


def test_cli_resolves_canonical_read_token(monkeypatch):
    calls = []

    def resolved(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(token="canonical-fixture", authenticated=True)

    monkeypatch.setattr(monitor, "resolve_credential", resolved, raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        ["monitor", "--repo", "fixture/repo", "--dry-run"],
    )

    def fake_scan(repo, token, dry_run, max_age_h, **kwargs):
        assert repo == "fixture/repo"
        assert token == "canonical-fixture"
        assert dry_run is True
        return {
            "complete": True,
            "scanned_prs": 0,
            "failed_runs": 0,
            "escalated": 0,
            "skipped_transient": 0,
            "below_confidence": 0,
            "already_addressed": 0,
            "planned": 0,
            "exit_code": 0,
            "errors": [],
            "details": [],
            "config": {},
        }

    monkeypatch.setattr(monitor, "scan", fake_scan)

    assert monitor.main() == 0
    assert calls


def test_cli_incomplete_scan_nonzero(api, monkeypatch, capsys):
    monkeypatch.setattr(
        monitor,
        "_list_open_prs",
        lambda *args: (_ for _ in ()).throw(ValueError("Incomplete pagination")),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["monitor", "--repo", "fixture/repo", "--token", "fixture", "--dry-run"],
    )
    assert monitor.main() == 1
    assert '"complete": false' in capsys.readouterr().out
