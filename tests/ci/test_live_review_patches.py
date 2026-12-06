"""Focused regressions for live PR 5906 review findings."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from codex_ml.metrics.text import token_accuracy
import codex_ml.training as training_package
from scripts.ci import merge_campaign

try:
    from cognitive_brain.integrations.memory_integration import _coerce_audit_result
except ModuleNotFoundError:
    _coerce_audit_result = None


def test_token_accuracy_rejects_flat_prediction_ids() -> None:
    with pytest.raises(ValueError, match="Nested list logits"):
        token_accuracy([0, 1], [0, 1])


def test_token_accuracy_accepts_nested_list_logits() -> None:
    assert token_accuracy([[5.0, 1.0], [1.0, 5.0]], [0, 1]) == 1.0


def test_missing_training_dependencies_fail_closed(monkeypatch) -> None:
    monkeypatch.setattr(training_package, "_legacy_run_functional_training", None)

    with pytest.raises(RuntimeError, match="Optional training dependencies"):
        training_package.run_functional_training({"dataset": {"train_texts": ["hello"]}})


@pytest.mark.skipif(_coerce_audit_result is None, reason="NumPy is not installed in this environment")
def test_audit_result_dictionary_preserves_alias_and_counts() -> None:
    audit = _coerce_audit_result({
        "audit_id": "audit-1",
        "risk_level": "high",
        "remediation_cost": 250.0,
        "compliance_score": 0.75,
        "business_impact": 0.6,
        "violations": ["V1", "V2"],
        "violation_count": 2,
        "pii_indicators": 3,
        "protected_attributes": {"region": "EU"},
        "repo_name": "Aries-Serpent/_codex_",
    })

    assert audit.compliance_score == 0.75
    assert audit.violation_count == 2
    assert audit.pii_indicators == 3
    assert audit.protected_attributes == {"region": "EU"}
    assert audit.repo_name == "Aries-Serpent/_codex_"


def test_merge_campaign_payload_has_commit_message(monkeypatch) -> None:
    pr = {
        "number": 5907,
        "title": "successor",
        "html_url": "https://github.com/Aries-Serpent/_codex_/pull/5907",
        "base": {"ref": "0D_base_", "sha": "b" * 40},
        "head": {"ref": "copilot/sub-pr-dependency-fold-5903-5905", "sha": "a" * 40, "repo": {"owner": {"login": "Aries-Serpent"}}},
        "mergeable": True,
        "mergeable_state": "clean",
    }
    captured = {}

    monkeypatch.setattr(
        merge_campaign,
        "resolve_credential",
        lambda operation, repository=None: SimpleNamespace(token="test-token", authenticated=True, source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        merge_campaign,
        "preflight",
        lambda repo, number, base, sha: {"recommendation": "merge", "gate": {"ready": True}},
    )

    def fake_request(method, url, token, payload=None):
        if method == "GET" and url.endswith("/pulls/5907"):
            return pr
        if method == "PUT":
            captured.update(payload or {})
            return {"merged": True, "sha": "c" * 40}
        return pr

    monkeypatch.setattr(merge_campaign, "_request_json", fake_request)

    report = merge_campaign.execute_pr("Aries-Serpent/_codex_", 5907, "a" * 40, dry_run=False)

    assert report["recommendation"] == "merge"
    assert "commit_message" in captured
    assert "skip ci" not in captured["commit_message"].lower()
