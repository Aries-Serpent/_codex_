"""Focused tests for the live mission preflight wrapper."""

from __future__ import annotations

from types import SimpleNamespace

from scripts.ci import mission_preflight


def _pr(*, sha: str = "a" * 40, base: str = "main", head: str = "0D_base_") -> dict:
    return {
        "state": "open",
        "draft": False,
        "mergeable": True,
        "mergeable_state": "clean",
        "body": "## Workflow Execution Checklist",
        "head": {"sha": sha, "ref": head},
        "base": {"ref": base, "sha": "b" * 40},
    }


def _patch_live_sources(monkeypatch, pr: dict, checks: list[dict], unresolved: int = 0) -> None:
    monkeypatch.setattr(
        mission_preflight,
        "resolve_credential",
        lambda operation, repository=None: SimpleNamespace(
            authenticated=True,
            source="CODEX_MASTER_KEY",
            token="test-token",
        ),
    )

    def fake_get(url: str, token: str):
        if "/pulls/5906" in url and url.endswith("/pulls/5906"):
            return pr
        if "/reviews?" in url:
            return [
                {
                    "commit_id": pr["head"]["sha"],
                    "state": "APPROVED",
                    "user": {"login": "cognitive-brain[bot]"},
                }
            ]
        if "/check-runs?" in url:
            return {"check_runs": checks}
        if url.endswith("/status"):
            return {"statuses": []}
        if "/compare/" in url:
            return {"status": "identical", "behind_by": 0, "ahead_by": 0}
        if url.endswith("/files?per_page=100"):
            return [{"filename": "src/example.py"}]
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(mission_preflight, "_get_json", fake_get)
    monkeypatch.setattr(
        mission_preflight, "_unresolved_review_threads", lambda *args, **kwargs: unresolved
    )
    monkeypatch.setattr(
        mission_preflight,
        "_wec_context",
        lambda pr_payload: {"present_in_pr": True, "canonical_marker_present": True},
    )


def test_stale_sha_stops(monkeypatch) -> None:
    pr = _pr()
    _patch_live_sources(
        monkeypatch,
        pr,
        [{"name": "Workflow Execution Gate", "status": "completed", "conclusion": "success"}],
    )

    report = mission_preflight.preflight("Aries-Serpent/_codex_", 5906, "main", sha="f" * 40)

    assert report["recommendation"] == "stop"
    assert report["sha_match"] is False


def test_unresolved_thread_fixes(monkeypatch) -> None:
    pr = _pr()
    _patch_live_sources(
        monkeypatch,
        pr,
        [{"name": "Workflow Execution Gate", "status": "completed", "conclusion": "success"}],
        unresolved=1,
    )

    report = mission_preflight.preflight(
        "Aries-Serpent/_codex_", 5906, "main", sha=pr["head"]["sha"]
    )

    assert report["recommendation"] == "fix"
    assert report["unresolved_threads"] == 1


def test_graphql_errors_fail_closed(monkeypatch) -> None:
    monkeypatch.setattr(
        mission_preflight,
        "_post_json",
        lambda *args, **kwargs: {"errors": [{"message": "GraphQL unavailable"}]},
    )

    try:
        mission_preflight._unresolved_review_threads("test-token", "Aries-Serpent", "_codex_", 5906)
    except RuntimeError as exc:
        assert "GraphQL returned errors" in str(exc)
    else:
        raise AssertionError("GraphQL errors must fail closed")


def test_pending_check_waits(monkeypatch) -> None:
    pr = _pr()
    _patch_live_sources(
        monkeypatch,
        pr,
        [{"name": "Workflow Execution Gate", "status": "in_progress", "conclusion": None}],
    )

    report = mission_preflight.preflight(
        "Aries-Serpent/_codex_", 5906, "main", sha=pr["head"]["sha"]
    )

    assert report["recommendation"] == "wait"
    assert report["checks"]["pending"] == 1
