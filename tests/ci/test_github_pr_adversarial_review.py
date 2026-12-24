from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import scripts.ci.github_pr_adversarial_review as pr_review
from scripts.ci.github_pr_adversarial_review import (
    _normalize_threads,
    _truncate_utf8,
    build_safe_cli_error,
    build_safe_cli_markdown,
    build_safe_cli_output,
    load_fixture,
    render_adversarial_pr_review,
    run_adversarial_pr_review,
    validate_identity,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = (
    PROJECT_ROOT
    / ".codex"
    / "agents"
    / "github-pr-adversarial-reviewer"
    / "fixtures"
    / "pr5917_reference.json"
)


def test_pr5917_fixture_replay_matches_reference_structure() -> None:
    payload = load_fixture(FIXTURE)
    result = run_adversarial_pr_review(payload)
    markdown = result["review_markdown"]

    assert "## Adversarial current-SHA review — COMMENT" in markdown
    assert "Repository: `Aries-Serpent/_codex_`" in markdown
    assert "`2b4d87fa4e6e24f164b2c36abe1e3638835a5473`" in markdown
    assert "`4d5a1996912aea407cf448aca88084c39cb7e95e`" in markdown
    assert "P1 (high; introduced; blocking)" in markdown
    assert "P2 (high; introduced; non-blocking)" in markdown
    assert "### Copyable review continuation block" in markdown
    assert "Adversarial PR 5917 continuation" in markdown
    assert "Agent review routing" in markdown
    assert "formal_review=none" not in markdown
    assert "disposition=COMMENTED" not in markdown
    assert "disposition=COMMENT" in markdown
    assert "open_threads=11" in markdown
    assert "no_merge=true" in markdown
    assert "no_deployment=true" in markdown
    assert "no_tenant_mutation=true" in markdown
    assert "No mergeability" in markdown
    assert result["publication"] == {
        "formal_review_authorized": False,
        "comment_mutation_authorized": False,
        "merge_authorized": False,
        "deployment_authorized": False,
        "tenant_mutation_authorized": False,
    }


def test_fixture_is_valid_json_and_carryover_is_bounded() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert payload["carryover_sessions"] == [
        "f7069f2a-81ee-4872-ace4-6565830b264a",
        "d7b04cb5-b0d2-4a9f-ae3d-9d3e4fd1774a",
    ]
    assert payload["review_threads"]["unresolved"] == 11
    validate_identity(
        payload["repository"],
        payload["pr_number"],
        payload["base_sha"],
        payload["head_sha"],
    )


@pytest.mark.parametrize(
    ("base_sha", "head_sha"),
    [
        ("short", "4" * 40),
        ("2" * 40, "g" * 40),
    ],
)
def test_identity_requires_exact_hex_shas(base_sha: str, head_sha: str) -> None:
    with pytest.raises(ValueError):
        validate_identity("Aries-Serpent/_codex_", 5917, base_sha, head_sha)


def test_review_routing_allows_only_mai_code_2_flash() -> None:
    assert pr_review.AGENT_REVIEW_MODEL_ALLOWLIST == ("MAI Code 2 Flash",)
    assert pr_review.AGENT_REVIEW_DEFAULT_MODEL == "MAI Code 2 Flash"

    payload = load_fixture(FIXTURE)
    with pytest.raises(ValueError, match="MAI Code 2 Flash"):
        pr_review.build_skill_payload(
            payload,
            supplied={"agent_review_routing": {"model": "MAI Code 2.1 Flash"}},
        )


def test_right_side_changed_lines_are_derived_from_patch_hunks() -> None:
    lines = pr_review._right_side_changed_lines([
        {
            "filename": "scripts/example.py",
            "patch": "@@ -10,2 +20,3 @@\n-old\n+new\n context\n+tail",
        }
    ])

    assert lines == {"scripts/example.py": {20, 21, 22}}


def test_collect_open_pr_numbers_deduplicates_and_paginates(monkeypatch) -> None:
    credential = SimpleNamespace(token="read-token", source="test")
    monkeypatch.setattr(pr_review, "resolve_credential", lambda *_args, **_kwargs: credential)

    def fake_get(url, _token):
        if "page=1" in url:
            return [{"number": 5917}, {"number": 5958}, {"number": 5917}]
        return []

    monkeypatch.setattr(pr_review, "_get_json", fake_get)

    assert pr_review.collect_open_pr_numbers("Aries-Serpent/_codex_") == [5917, 5958]


def test_comment_payload_is_commit_bound_and_comment_only() -> None:
    payload = pr_review.build_comment_review_payload(
        repository="Aries-Serpent/_codex_",
        pr_number=5917,
        base_sha="2" * 40,
        head_sha="4" * 40,
        body="Adversarial current-SHA review — COMMENT",
        inline_comments=[],
    )

    assert payload == {
        "commit_id": "4" * 40,
        "event": "COMMENT",
        "body": "Adversarial current-SHA review — COMMENT",
        "comments": [],
    }


def test_publication_actor_requires_mbaetiong(monkeypatch) -> None:
    credential = SimpleNamespace(token="secret", source="test")
    monkeypatch.setattr(pr_review, "resolve_credential", lambda *_args, **_kwargs: credential)
    monkeypatch.setattr(pr_review, "_get_json", lambda *_args: {"login": "unexpected-bot"})

    with pytest.raises(RuntimeError, match="unexpected-bot"):
        pr_review._verify_publication_actor("Aries-Serpent/_codex_")


def test_publish_comment_rejects_stale_head(monkeypatch) -> None:
    credential = SimpleNamespace(token="secret", source="test")
    monkeypatch.setattr(pr_review, "resolve_credential", lambda *_args, **_kwargs: credential)
    monkeypatch.setattr(pr_review, "_verify_publication_actor", lambda *_args: {"actor": "mbaetiong"})
    monkeypatch.setattr(
        pr_review,
        "_get_json",
        lambda *_args: {
            "state": "open",
            "base": {"sha": "2" * 40},
            "head": {"sha": "5" * 40},
        },
    )

    with pytest.raises(RuntimeError, match="head changed"):
        pr_review.publish_comment_review(
            repository="Aries-Serpent/_codex_",
            pr_number=5917,
            base_sha="2" * 40,
            head_sha="4" * 40,
            body="review",
        )


def test_publish_comment_posts_one_atomic_comment(monkeypatch) -> None:
    credential = SimpleNamespace(token="secret", source="test")
    posts: list[dict] = []
    monkeypatch.setattr(pr_review, "resolve_credential", lambda *_args, **_kwargs: credential)
    monkeypatch.setattr(pr_review, "_verify_publication_actor", lambda *_args: {"actor": "mbaetiong"})
    monkeypatch.setattr(
        pr_review,
        "_get_json",
        lambda *_args: {
            "state": "open",
            "base": {"sha": "2" * 40},
            "head": {"sha": "4" * 40},
        },
    )

    def fake_post(_url, _token, payload):
        posts.append(payload)
        return {"id": 123}

    monkeypatch.setattr(pr_review, "_post_json", fake_post)

    published = pr_review.publish_comment_review(
        repository="Aries-Serpent/_codex_",
        pr_number=5917,
        base_sha="2" * 40,
        head_sha="4" * 40,
        body="Adversarial current-SHA review — COMMENT",
    )

    assert len(posts) == 1
    assert posts[0]["event"] == "COMMENT"
    assert posts[0]["commit_id"] == "4" * 40
    assert published["review_id"] == 123


def test_outdated_thread_does_not_suppress_current_finding() -> None:
    nodes = [
        {
            "isResolved": False,
            "isOutdated": True,
            "comments": {
                "nodes": [
                    {
                        "databaseId": 1,
                        "url": "https://github.com/example/outdated",
                        "body": "Private P2 duplicate",
                        "path": "scripts/ci/github_pr_adversarial_review.py",
                        "line": 735,
                        "author": {"login": "reviewer"},
                    }
                ]
            },
        }
    ]
    inventory = _normalize_threads(nodes)
    assert inventory["unresolved"] == 0
    assert inventory["outdated"] == 1
    assert inventory["unresolved_comments"] == []

    finding = {
        "severity": "P2",
        "confidence": "high",
        "file": "scripts/ci/github_pr_adversarial_review.py",
        "line": 735,
        "observed": "Private P2 duplicate",
    }
    deduped = pr_review._dedupe_findings([finding], inventory["unresolved_comments"])
    assert deduped == [finding]


def test_thread_inventory_deduplicates_comments() -> None:
    nodes = [
        {
            "isResolved": False,
            "isOutdated": False,
            "comments": {
                "nodes": [
                    {
                        "databaseId": 4868009470,
                        "url": "https://github.com/example/discussion_r4868009470",
                        "body": "PII redaction finding",
                        "path": "tools/analyze.py",
                        "line": 203,
                        "author": {"login": "reviewer"},
                    },
                    {
                        "databaseId": 4868009470,
                        "url": "https://github.com/example/discussion_r4868009470",
                        "body": "PII redaction finding",
                        "path": "tools/analyze.py",
                        "line": 203,
                        "author": {"login": "reviewer"},
                    },
                ]
            },
        }
    ]
    inventory = _normalize_threads(nodes)
    assert inventory["total"] == 1
    assert inventory["unresolved"] == 1
    assert inventory["resolved"] == 0
    assert len(inventory["unresolved_comments"]) == 1


def test_nested_thread_comment_pagination(monkeypatch) -> None:
    def fake_post(_url: str, _token: str, payload: dict) -> dict:
        cursor = payload["variables"]["cursor"]
        if cursor is None:
            return {
                "data": {
                    "node": {
                        "comments": {
                            "pageInfo": {"hasNextPage": True, "endCursor": "comment-cursor-2"},
                            "nodes": [
                                {
                                    "databaseId": 1,
                                    "url": "https://github.com/example/comment/1",
                                    "body": "first",
                                    "path": "a.py",
                                    "line": 10,
                                    "author": {"login": "reviewer"},
                                }
                            ],
                        }
                    }
                }
            }
        assert cursor == "comment-cursor-2"
        return {
            "data": {
                "node": {
                    "comments": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [
                            {
                                "databaseId": 2,
                                "url": "https://github.com/example/comment/2",
                                "body": "second",
                                "path": "a.py",
                                "line": 20,
                                "author": {"login": "reviewer"},
                            }
                        ],
                    }
                }
            }
        }

    monkeypatch.setattr(pr_review, "_post_json", fake_post)
    comments = pr_review._collect_thread_comments("read-token", "thread-id")
    assert [comment["databaseId"] for comment in comments] == [1, 2]


def test_nested_thread_comment_error_persists_across_thread_pages(monkeypatch) -> None:
    def fake_post(_url: str, _token: str, payload: dict) -> dict:
        cursor = payload["variables"]["cursor"]
        if cursor is None:
            return {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "reviewThreads": {
                                "pageInfo": {"hasNextPage": True, "endCursor": "thread-cursor-2"},
                                "nodes": [
                                    {
                                        "id": "thread-1",
                                        "isResolved": False,
                                        "isOutdated": False,
                                        "comments": {"nodes": []},
                                    }
                                ],
                            }
                        }
                    }
                }
            }
        assert cursor == "thread-cursor-2"
        return {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [
                                {
                                    "id": "thread-2",
                                    "isResolved": False,
                                    "isOutdated": False,
                                    "comments": {"nodes": []},
                                }
                            ],
                        }
                    }
                }
            }
        }

    def fake_collect_thread(_token: str, thread_id: str) -> list[dict]:
        if thread_id == "thread-1":
            raise RuntimeError("nested comment page unavailable")
        return []

    monkeypatch.setattr(pr_review, "_post_json", fake_post)
    monkeypatch.setattr(pr_review, "_collect_thread_comments", fake_collect_thread)
    inventory = pr_review.collect_review_threads(
        "read-token",
        "Aries-Serpent/_codex_",
        5917,
    )
    assert inventory["available"] is False
    assert inventory["reason"] == "nested comment page unavailable"
    assert inventory["unresolved"] is None
    assert inventory["outdated"] is None


def test_security_inventory_rejects_unbound_code_alerts(monkeypatch) -> None:
    monkeypatch.setattr(
        pr_review,
        "_paginate",
        lambda url, token: [
            {
                "number": 1,
                "most_recent_instance": {
                    "commit_sha": "a" * 40,
                    "ref": "refs/heads/base",
                },
            }
        ],
    )
    inventory = pr_review.collect_security_inventory(
        "read-token",
        "Aries-Serpent/_codex_",
        "b" * 40,
    )
    assert inventory["code_scanning"]["available"] is False
    assert inventory["code_scanning"]["alerts"] == []
    assert inventory["secret_scanning"]["available"] is False
    assert inventory["secret_scanning"]["alerts"] == []


def test_security_inventory_accepts_exact_head_code_alert(monkeypatch) -> None:
    head_sha = "b" * 40
    monkeypatch.setattr(
        pr_review,
        "_paginate",
        lambda url, token: [
            {
                "number": 1,
                "most_recent_instance": {
                    "commit_sha": head_sha,
                    "ref": f"refs/heads/{head_sha}",
                },
            }
        ],
    )
    inventory = pr_review.collect_security_inventory(
        "read-token",
        "Aries-Serpent/_codex_",
        head_sha,
    )
    assert inventory["code_scanning"]["available"] is True
    assert len(inventory["code_scanning"]["alerts"]) == 1


@pytest.mark.parametrize(
    ("final_head", "final_base", "expected"),
    [
        (
            "a" * 40,
            "2b4d87fa4e6e24f164b2c36abe1e3638835a5473",  # pragma: allowlist secret
            "head SHA",
        ),  # pragma: allowlist secret
        (
            "4d5a1996912aea407cf448aca88084c39cb7e95e",  # pragma: allowlist secret
            "a" * 40,
            "base SHA",
        ),  # pragma: allowlist secret
    ],
)
def test_live_context_rebind_rejects_mid_collection_change(
    monkeypatch,
    final_head: str,
    final_base: str,
    expected: str,
) -> None:
    initial_head = "4d5a1996912aea407cf448aca88084c39cb7e95e"  # pragma: allowlist secret
    initial_base = "2b4d87fa4e6e24f164b2c36abe1e3638835a5473"  # pragma: allowlist secret
    pull_calls = 0

    monkeypatch.setattr(
        pr_review,
        "resolve_credential",
        lambda *args, **kwargs: SimpleNamespace(token="read-token"),
    )
    monkeypatch.setattr(pr_review, "_paginate", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        pr_review,
        "collect_review_threads",
        lambda *args, **kwargs: {
            "total": 0,
            "resolved": 0,
            "unresolved": 0,
            "outdated": 0,
            "available": True,
            "reason": None,
            "unresolved_comments": [],
        },
    )
    monkeypatch.setattr(
        pr_review,
        "collect_security_inventory",
        lambda *args, **kwargs: {"available": True},
    )

    def fake_get(url: str, _token: str) -> dict:
        nonlocal pull_calls
        if "/pulls/5917" in url:
            pull_calls += 1
            if pull_calls == 1:
                head = initial_head
                base = initial_base
            else:
                head = final_head
                base = final_base
            return {
                "title": "Reference PR",
                "body": "Reference body",
                "head": {"sha": head},
                "base": {"sha": base},
            }
        if "/check-runs" in url:
            return {"check_runs": []}
        if "/actions/runs" in url:
            return {"workflow_runs": []}
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(pr_review, "_get_json", fake_get)
    with pytest.raises(RuntimeError, match=expected):
        pr_review.collect_live_pr_context(
            "Aries-Serpent/_codex_",
            5917,
            sha=initial_head,
        )


def test_live_context_workflow_query_is_filtered_by_head_sha(monkeypatch) -> None:
    initial_head = "4d5a1996912aea407cf448aca88084c39cb7e95e"  # pragma: allowlist secret
    initial_base = "2b4d87fa4e6e24f164b2c36abe1e3638835a5473"  # pragma: allowlist secret
    pull_calls = 0
    action_urls: list[str] = []

    monkeypatch.setattr(
        pr_review,
        "resolve_credential",
        lambda *args, **kwargs: SimpleNamespace(token="read-token"),
    )
    monkeypatch.setattr(pr_review, "_paginate", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        pr_review,
        "collect_review_threads",
        lambda *args, **kwargs: {
            "total": 0,
            "resolved": 0,
            "unresolved": 0,
            "outdated": 0,
            "available": True,
            "reason": None,
            "unresolved_comments": [],
        },
    )
    monkeypatch.setattr(
        pr_review,
        "collect_security_inventory",
        lambda *args, **kwargs: {"available": True},
    )

    def fake_get(url: str, _token: str) -> dict:
        nonlocal pull_calls
        if "/pulls/5917" in url:
            pull_calls += 1
            return {
                "title": "Reference PR",
                "body": "Reference body",
                "head": {"sha": initial_head},
                "base": {"sha": initial_base},
            }
        if "/check-runs" in url:
            return {"check_runs": []}
        if "/actions/runs" in url:
            action_urls.append(url)
            return {"workflow_runs": []}
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(pr_review, "_get_json", fake_get)
    context = pr_review.collect_live_pr_context(
        "Aries-Serpent/_codex_",
        5917,
        sha=initial_head,
    )
    assert context["head_sha"] == initial_head
    assert action_urls
    assert f"head_sha={initial_head}" in action_urls[0]


def test_merge_payload_context_preserves_live_evidence() -> None:
    context = {
        "repository": "Aries-Serpent/_codex_",
        "pr_number": 5919,
        "base_sha": "2" * 40,
        "head_sha": "7" * 40,
        "objective": "Live objective",
        "source": "LIVE-BOUND-SOURCE",
        "changed_files": 1,
        "commits": 1,
        "review_threads": {"available": True, "unresolved": 0},
        "issue_comments": 0,
        "check_runs": {},
        "workflow_runs": {},
        "security": {"available": True},
    }
    merged = pr_review.merge_payload_context(
        context,
        {
            "objective": "FORGED objective",
            "source": "FORGED source",
            "findings": [{"severity": "P1", "observed": "Caller finding"}],
            "disposition": "APPROVED",
            "formal_review": "6274462102",
            "next_owner": "FORGED owner",
        },
    )
    assert merged["objective"] == "Live objective"
    assert merged["source"] == "LIVE-BOUND-SOURCE"
    assert merged["head_sha"] == "7" * 40
    assert merged["findings"][0]["observed"] == "Caller finding"
    assert "disposition" not in merged
    assert "formal_review" not in merged
    assert "next_owner" not in merged


def test_profile_is_read_only_and_wraps_existing_skill() -> None:
    profile = yaml.safe_load(
        (
            PROJECT_ROOT / ".codex" / "agents" / "github-pr-adversarial-reviewer" / "agent.yaml"
        ).read_text(encoding="utf-8")
    )
    assert profile["authority"] == "none"
    assert profile["execution"]["read_only"] is True
    assert profile["execution"]["may_publish_review"] is False
    assert profile["execution"]["may_mutate_pr"] is False
    assert profile["execution"]["may_merge"] is False
    assert profile["execution"]["may_deploy"] is False
    assert profile["execution"]["may_mutate_tenant"] is False
    assert profile["skills"][0]["id"] == "rubber.duck.adversarial.review"
    assert profile["skills"][0]["entrypoint"] == "rubber_duck_adversarial_review"


def test_reconciler_does_not_authorize_publication_or_execution() -> None:
    payload = load_fixture(FIXTURE)
    result = run_adversarial_pr_review(payload)
    reconciler = result["reconciler"]
    assert reconciler["approval_authority"] is False
    assert reconciler["execution_authorized"] is False
    assert reconciler["patch_authored"] is False
    assert reconciler["mutation_authorized"] is False
    assert reconciler["publication_authorized"] is False
    assert reconciler["authenticated_review"] is False
    assert reconciler["production_proof"] is False


def test_deduplicated_findings_preserve_severity_order() -> None:
    payload = load_fixture(FIXTURE)
    payload["findings"].append(
        {
            "severity": "P1",
            "confidence": "high",
            "file": "src/aries_serpent_core/skills/assurance.py",
            "line": 775,
            "observed": "A holdout check can be mislabeled and still pass.",
        }
    )
    markdown = render_adversarial_pr_review(payload)
    assert markdown.count("A holdout check can be mislabeled and still pass.") == 1
    assert markdown.index("P1") < markdown.index("P2")


def test_deduplicated_findings_skip_equivalent_unresolved_thread() -> None:
    payload = load_fixture(FIXTURE)
    payload["findings"] = [
        {
            "severity": "P1",
            "confidence": "high",
            "classification": "introduced",
            "blocking": True,
            "file": "src/example.py",
            "line": 56,
            "observed": "Private-key assignment is not redacted.",
        }
    ]
    payload["review_threads"] = {
        "available": True,
        "unresolved": 1,
        "threads": [],
        "unresolved_comments": [
            {
                "url": "https://github.com/example/discussion_r1",
                "body": "Private-key assignment is not redacted.",
                "path": "src/example.py",
                "line": 56,
            }
        ],
    }
    markdown = render_adversarial_pr_review(payload)
    assert (
        "Private-key assignment is not redacted."
        not in markdown.split("### Unresolved review comments")[0]
    )


def test_diff_truncation_is_explicit_in_review_inventory() -> None:
    payload = load_fixture(FIXTURE)
    payload["diff_truncated"] = True
    payload["patchless_files"] = [{"previous": "old.py", "current": "new.py"}]
    markdown = render_adversarial_pr_review(payload)
    assert "| Bounded diff | Truncated |" in markdown
    assert "| Patchless files | 1 |" in markdown


def test_render_reports_unknown_open_threads_when_inventory_failed() -> None:
    payload = load_fixture(FIXTURE)
    payload["review_threads"] = {
        "available": False,
        "reason": "nested comment pagination unavailable",
        "unresolved": None,
        "outdated": None,
        "threads": [],
        "unresolved_comments": [],
    }
    markdown = render_adversarial_pr_review(payload)
    assert (
        "| Open unresolved / resolved / outdated review threads | unknown / unknown / unknown |"
        in markdown
    )
    assert "open_threads=unknown" in markdown


def test_utf8_diff_truncation_is_byte_bounded() -> None:
    text = "ascii-" + ("é" * 40)
    truncated = _truncate_utf8(text, 12)
    assert len(truncated.encode("utf-8")) <= 12


def test_safe_cli_output_excludes_raw_payload_and_reconciler() -> None:
    payload = load_fixture(FIXTURE)
    payload["objective"] = "Review ghp_abcdefghijklmnopqrstuvwxyz"
    payload["source"] = "jane.doe@example.com 555-123-4567 10.20.30.40"
    result = run_adversarial_pr_review(payload)

    safe_output = build_safe_cli_output(result)
    serialized = json.dumps(safe_output, sort_keys=True)

    assert "payload" not in safe_output
    assert "reconciler" not in safe_output
    assert "review_markdown" not in safe_output
    assert "ghp_" not in serialized
    assert "jane.doe@example.com" not in serialized
    assert "555-123-4567" not in serialized
    assert "10.20.30.40" not in serialized


def test_safe_cli_markdown_cumulatively_redacts_sensitive_text() -> None:
    payload = load_fixture(FIXTURE)
    payload["findings"].append(
        {
            "severity": "P1",
            "confidence": "high",
            "classification": "introduced",
            "blocking": True,
            "file": "src/example.py",
            "line": 56,
            "observed": (
                "token=ghp_abcdefghijklmnopqrstuvwxyz "
                "jane.doe@example.com 555-123-4567 "
                "10.20.30.40 https://tenant.example.test/private"
            ),
            "remediation": "Remove api_key=abcdefghijklmnop",
        }
    )
    result = run_adversarial_pr_review(payload)
    markdown = build_safe_cli_markdown(result)

    assert "ghp_" not in markdown
    assert "jane.doe@example.com" not in markdown
    assert "555-123-4567" not in markdown
    assert "10.20.30.40" not in markdown
    assert "tenant.example.test" not in markdown
    assert "api_key" not in markdown
    assert "[REDACTED" in markdown


def test_safe_cli_markdown_redacts_fine_grained_pat_and_private_key() -> None:
    private_key_name = "PRIVATE_" + "KEY"  # pragma: allowlist secret
    private_key_assignment = private_key_name + "=synthetic-key-canary"  # pragma: allowlist secret
    pem_header = "-----BEGIN " + "PRIVATE " + "KEY-----"  # pragma: allowlist secret
    pem_footer = "-----END " + "PRIVATE " + "KEY-----"  # pragma: allowlist secret
    sanitized = pr_review._sanitize_external_text(
        "github_pat_11AA0123456789_BBBBBBBBBBBBBBBBBBBBBBBBBBBBBB "
        f"{private_key_assignment} "
        f"{pem_header}abc123{pem_footer}"
    )

    assert "github_pat_" not in sanitized
    assert "PRIVATE_KEY=" not in sanitized
    assert "BEGIN PRIVATE KEY" not in sanitized  # pragma: allowlist secret
    assert "[REDACTED" in sanitized

    log_sanitized = pr_review.sanitize_log_message(
        "github_pat_11AA0123456789_BBBBBBBBBBBBBBBBBBBBBBBBBBBBBB "
        f"{private_key_name}=synthetic-key-canary"
    )
    assert "github_pat_" not in log_sanitized
    assert "PRIVATE_KEY=" not in log_sanitized


def test_safe_external_text_redacts_multiline_pem_bare_github_and_bearer_tokens() -> None:
    pem_header = "-----BEGIN " + "PRIVATE " + "KEY-----"  # pragma: allowlist secret
    pem_footer = "-----END " + "PRIVATE " + "KEY-----"  # pragma: allowlist secret
    encrypted_pem_header = (
        "-----BEGIN " + "ENCRYPTED PRIVATE " + "KEY-----"  # pragma: allowlist secret
    )  # pragma: allowlist secret
    encrypted_pem_footer = (
        "-----END " + "ENCRYPTED PRIVATE " + "KEY-----"  # pragma: allowlist secret
    )  # pragma: allowlist secret
    pgp_header = "-----BEGIN PGP PRIVATE KEY BLOCK-----"  # pragma: allowlist secret
    pgp_footer = "-----END PGP PRIVATE KEY BLOCK-----"  # pragma: allowlist secret
    short_bearer = "Bear" + "er abc123"
    x_bearer = "X-" + "Bear" + "er xyz789"
    sanitized = pr_review._sanitize_external_text(
        f"{pem_header}\nsynthetic-private-key-body\n{pem_footer}\n"
        f"{encrypted_pem_header}\nsynthetic-encrypted-body\n{encrypted_pem_footer}\n"
        f"{pgp_header}\nsynthetic-pgp-body\n{pgp_footer}\n"
        "ghu_" + "A" * 24 + " "
        "ghr_" + "B" * 24 + " "
        "glpat-" + "D" * 24 + " "
        "xoxb-" + "E" * 24 + " "
        "xoxp-" + "F" * 24 + " "
        "xoxc-" + "G" * 24 + " "
        "xoxs-" + "H" * 24 + " "
        "Authorization: Bearer " + "C" * 24 + " " + short_bearer + " " + x_bearer
    )

    assert "PRIVATE KEY" not in sanitized
    assert "ghu_" not in sanitized
    assert "ghr_" not in sanitized
    assert "glpat-" not in sanitized
    assert "xoxb-" not in sanitized
    assert "xoxp-" not in sanitized
    assert "abc123" not in sanitized
    assert "xyz789" not in sanitized
    assert "Bearer " not in sanitized
    assert "[REDACTED" in sanitized


def test_safe_cli_error_excludes_exception_text() -> None:
    exc = RuntimeError("ghp_abcdefghijklmnopqrstuvwxyz at jane.doe@example.com")
    safe_error = build_safe_cli_error(exc)

    assert safe_error == {
        "ok": False,
        "error": "review_execution_failed",
        "category": "RuntimeError",
    }
    assert "ghp_" not in json.dumps(safe_error)
    assert "jane.doe@example.com" not in json.dumps(safe_error)


def test_runner_json_stdout_contains_only_allowlisted_fields() -> None:
    runner = PROJECT_ROOT / ".codex" / "agents" / "github-pr-adversarial-reviewer" / "run.py"
    proc = subprocess.run(
        [sys.executable, str(runner), "--fixture", str(FIXTURE), "--json"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0
    output = json.loads(proc.stdout)
    assert "payload" not in output
    assert "reconciler" not in output
    assert "review_markdown" not in output
    assert output["publication"]["formal_review_authorized"] is False


def test_runner_minimal_payload_returns_safe_error_not_keyerror() -> None:
    runner = PROJECT_ROOT / ".codex" / "agents" / "github-pr-adversarial-reviewer" / "run.py"
    proc = subprocess.run(
        [
            sys.executable,
            str(runner),
            "--payload",
            '{"objective":"x","evidence":[]}',
            "--json",
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    output = json.loads(proc.stdout)
    assert output["error"] == "review_execution_failed"
    assert "repository" not in output


def test_runner_markdown_output_redacts_sensitive_payload(tmp_path) -> None:
    runner = PROJECT_ROOT / ".codex" / "agents" / "github-pr-adversarial-reviewer" / "run.py"
    output = tmp_path / "review.md"
    payload = {
        "repository": "Aries-Serpent/_codex_",
        "pr_number": 5917,
        "base_sha": "2" * 40,
        "head_sha": "4" * 40,
        "objective": "Security review",
        "findings": [
            {
                "severity": "P1",
                "confidence": "high",
                "classification": "introduced",
                "blocking": True,
                "file": "src/example.py",
                "line": 56,
                "observed": (
                    "ghp_abcdefghijklmnopqrstuvwxyz "
                    "jane.doe@example.com 555-123-4567 "
                    "10.20.30.40 https://tenant.example.test/private"
                ),
            }
        ],
    }
    proc = subprocess.run(
        [
            sys.executable,
            str(runner),
            "--payload",
            json.dumps(payload),
            "--output",
            str(output),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0
    assert "ghp_" not in proc.stdout
    assert "jane.doe@example.com" not in proc.stdout
    markdown = output.read_text(encoding="utf-8")
    assert "ghp_" not in markdown
    assert "jane.doe@example.com" not in markdown
    assert "555-123-4567" not in markdown
    assert "10.20.30.40" not in markdown
    assert "tenant.example.test" not in markdown
