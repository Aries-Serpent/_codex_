"""Offline evidence and side-effect boundaries for the proactive monitor."""

from __future__ import annotations

import importlib.util
import json
import os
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


def test_reader_denial_is_explicit_nonzero():
    def reader():
        raise urllib.error.HTTPError("fixture", 403, "Forbidden", {}, None)

    result = monitor.monitor_until_converged(reader, max_iterations=3)
    assert result["exit_code"] == 1
    assert result["iterations"] == 1
    assert result["errors"] == ["Reader failed: HTTP 403"]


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
