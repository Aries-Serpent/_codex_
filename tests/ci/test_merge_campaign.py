"""Focused tests for the merge campaign orchestrator."""

from __future__ import annotations

from types import SimpleNamespace

from scripts.ci import merge_campaign


def _pr(number: int, *, base: str, head: str, sha: str) -> dict:
    return {
        "number": number,
        "title": f"PR {number}",
        "html_url": f"https://github.com/Aries-Serpent/_codex_/pull/{number}",
        "mergeable": True,
        "mergeable_state": "clean",
        "base": {"ref": base, "sha": "b" * 40},
        "head": {"ref": head, "sha": sha, "repo": {"owner": {"login": "Aries-Serpent"}}},
    }


def test_classify_promotion_and_sub_pr_lanes() -> None:
    promotion = merge_campaign.classify_pr(_pr(5906, base="main", head="0D_base_", sha="a" * 40))
    dependabot = merge_campaign.classify_pr(_pr(5903, base="0D_base_", head="dependabot/pip/filelock", sha="c" * 40))
    direct = merge_campaign.classify_pr(_pr(5903, base="main", head="dependabot/pip/filelock", sha="c" * 40))

    assert promotion["lane"] == "promotion"
    assert promotion["authorized"] is True
    assert dependabot["lane"] == "dependency-sub-pr"
    assert dependabot["authorized"] is True
    assert direct["lane"] == "invalid-direct-main-sub-pr"
    assert direct["authorized"] is False


def test_execute_pr_stops_on_stale_sha(monkeypatch) -> None:
    pr = _pr(5903, base="0D_base_", head="dependabot/pip/filelock", sha="a" * 40)
    monkeypatch.setattr(
        merge_campaign,
        "resolve_credential",
        lambda operation, repository=None: SimpleNamespace(token="test-token", authenticated=True, source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        merge_campaign,
        "_request_json",
        lambda method, url, token, payload=None: pr,
    )

    report = merge_campaign.execute_pr("Aries-Serpent/_codex_", 5903, "b" * 40, dry_run=True)

    assert report["recommendation"] == "stop"
    assert report["reason"] == "stale SHA"


def test_execute_pr_rejects_direct_main_dependency(monkeypatch) -> None:
    pr = _pr(5903, base="main", head="dependabot/pip/filelock", sha="a" * 40)
    monkeypatch.setattr(
        merge_campaign,
        "resolve_credential",
        lambda operation, repository=None: SimpleNamespace(token="test-token", authenticated=True, source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        merge_campaign,
        "_request_json",
        lambda method, url, token, payload=None: pr,
    )

    report = merge_campaign.execute_pr("Aries-Serpent/_codex_", 5903, "a" * 40, dry_run=True)

    assert report["recommendation"] == "fix"
    assert "0D_base_" in report["reason"]


def test_execute_pr_dry_run_waits_on_not_ready(monkeypatch) -> None:
    pr = _pr(5906, base="main", head="0D_base_", sha="a" * 40)
    monkeypatch.setattr(
        merge_campaign,
        "resolve_credential",
        lambda operation, repository=None: SimpleNamespace(token="test-token", authenticated=True, source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        merge_campaign,
        "_request_json",
        lambda method, url, token, payload=None: pr,
    )
    monkeypatch.setattr(
        merge_campaign,
        "preflight",
        lambda repo, number, base, sha: {
            "recommendation": "wait",
            "gate": {"ready": False, "required_check": {"passed": 40, "pending": 12, "failed": 0}},
        },
    )

    report = merge_campaign.execute_pr("Aries-Serpent/_codex_", 5906, "a" * 40, dry_run=True)

    assert report["recommendation"] == "wait"
    assert report["dry_run"] is True
