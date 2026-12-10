from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from scripts.ci.github_pr_adversarial_review import (
    _normalize_threads,
    _truncate_utf8,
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

    assert "## Adversarial current-SHA review — COMMENTED" in markdown
    assert "Repository: `Aries-Serpent/_codex_`" in markdown
    assert "`2b4d87fa4e6e24f164b2c36abe1e3638835a5473`" in markdown
    assert "`4d5a1996912aea407cf448aca88084c39cb7e95e`" in markdown
    assert "P1 (high; introduced; blocking)" in markdown
    assert "P2 (high; introduced; non-blocking)" in markdown
    assert "### Copyable review continuation block" in markdown
    assert "formal_review=6274462102" in markdown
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


def test_diff_truncation_is_explicit_in_review_inventory() -> None:
    payload = load_fixture(FIXTURE)
    payload["diff_truncated"] = True
    payload["patchless_files"] = [{"previous": "old.py", "current": "new.py"}]
    markdown = render_adversarial_pr_review(payload)
    assert "| Bounded diff | Truncated |" in markdown
    assert "| Patchless files | 1 |" in markdown


def test_utf8_diff_truncation_is_byte_bounded() -> None:
    text = "ascii-" + ("é" * 40)
    truncated = _truncate_utf8(text, 12)
    assert len(truncated.encode("utf-8")) <= 12
