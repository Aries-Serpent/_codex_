"""Focused tests for the exact-SHA CI watcher."""

from __future__ import annotations

from scripts.ci import exact_ci_watch


def test_classify_check_states() -> None:
    assert exact_ci_watch.classify_check({"status": "in_progress", "conclusion": None}) == "pending"
    assert exact_ci_watch.classify_check({"status": "completed", "conclusion": "success"}) == "passed"
    assert exact_ci_watch.classify_check({"status": "completed", "conclusion": "skipped"}) == "skipped"
    assert exact_ci_watch.classify_check({"status": "completed", "conclusion": "startup_failure"}) == "startup_failure"
    assert exact_ci_watch.classify_check({"status": "completed", "conclusion": "action_required"}) == "action_required"


def test_watch_stops_on_failed(monkeypatch) -> None:
    monkeypatch.setattr(
        exact_ci_watch,
        "preflight",
        lambda *args, **kwargs: {
            "recommendation": "fix",
            "head_sha": args[3] if len(args) > 3 else "a" * 40,
            "sha_match": True,
            "gate": {"required_check": {"passed": 1, "pending": 0, "failed": 1, "failures": ["CodeQL"]}},
        },
    )

    report = exact_ci_watch.watch_exact_sha("Aries-Serpent/_codex_", 5907, "0D_base_", "a" * 40, max_polls=3)

    assert report["terminal"] is True
    assert report["observations"][-1]["recommendation"] == "fix"


def test_watch_waits_until_terminal(monkeypatch) -> None:
    calls = {"count": 0}

    def fake_preflight(*args, **kwargs):
        calls["count"] += 1
        recommendation = "wait" if calls["count"] == 1 else "merge"
        return {
            "recommendation": recommendation,
            "head_sha": "a" * 40,
            "sha_match": True,
            "gate": {"required_check": {"passed": calls["count"], "pending": 1 if calls["count"] == 1 else 0, "failed": 0}},
        }

    monkeypatch.setattr(exact_ci_watch, "preflight", fake_preflight)

    report = exact_ci_watch.watch_exact_sha(
        "Aries-Serpent/_codex_",
        5907,
        "0D_base_",
        "a" * 40,
        max_polls=3,
        interval_seconds=0,
        sleeper=lambda _: None,
    )

    assert report["terminal"] is True
    assert len(report["observations"]) == 2
    assert report["observations"][-1]["recommendation"] == "merge"
