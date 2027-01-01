"""Focused tests for evidence-gated learning promotion and demotion."""

from __future__ import annotations

from datetime import datetime, timezone

from codex.autonomy.learning.episodes import (
    PromotionEvidence,
    PromotionPolicy,
    PromotionState,
)
from codex.autonomy.state_db import UnifiedStateDB


HEAD = "e1c4a5056885e37472b2911c59ba5ef192a41a77"  # pragma: allowlist secret
BASE = "8f32d456f7385701bc0b16c58ef9e4637b8d2623"  # pragma: allowlist secret


def _evidence(**changes: object) -> PromotionEvidence:
    values: dict[str, object] = {
        "source_sha": HEAD,
        "candidate_sha": HEAD,
        "base_sha": BASE,
        "diff_hash": "d" * 64,
        "gate_evidence_digest": "1" * 64,
        "independent_review_digest": "2" * 64,
        "reproduction_digest": "3" * 64,
        "authority_digest": "4" * 64,
        "verifier_identity": "independent-verifier",
        "expires_at": "2099-01-01T00:00:00Z",
        "all_gates_passed": True,
        "independent_reproduction": True,
        "freshness_pass": True,
    }
    values.update(changes)
    return PromotionEvidence(**values)  # type: ignore[arg-type]


def test_promotion_policy_requires_complete_external_evidence() -> None:
    complete = PromotionPolicy().evaluate(
        _evidence(),
        success=True,
        now=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    missing_reproduction = PromotionPolicy().evaluate(
        _evidence(independent_reproduction=False),
        success=True,
        now=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    expired = PromotionPolicy().evaluate(
        _evidence(expires_at="2026-12-31T00:00:00Z"),
        success=True,
        now=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )

    assert complete.state is PromotionState.PASS
    assert complete.action == "promote"
    assert missing_reproduction.state is PromotionState.UNKNOWN
    assert expired.state is PromotionState.BLOCKED


def test_promotion_policy_demotes_failed_repairs_explicitly() -> None:
    decision = PromotionPolicy().evaluate(
        _evidence(),
        success=False,
        now=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )

    assert decision.state is PromotionState.BLOCKED
    assert decision.action == "demote"


def test_state_db_promotes_only_external_verified_success(tmp_path) -> None:
    with UnifiedStateDB(tmp_path) as database:
        database.record_episode(
            episode_id="gate-only-success",
            task_id="gate-only",
            traceback_signature="G0-G5 passed",
            diff_hash="d" * 64,
            outcome="G5:passed",
            gate_verified=True,
            success=True,
        )
        gate_only = database.consolidate_patterns()

        evidence = _evidence()
        database.record_episode(
            episode_id="external-success",
            task_id="external",
            traceback_signature="G0-G5 passed",
            diff_hash=evidence.diff_hash,
            outcome="G5:passed",
            gate_verified=True,
            success=True,
            source_sha=evidence.source_sha,
            candidate_sha=evidence.candidate_sha,
            base_sha=evidence.base_sha,
            gate_evidence_digest=evidence.gate_evidence_digest,
            independent_review_digest=evidence.independent_review_digest,
            reproduction_digest=evidence.reproduction_digest,
            authority_digest=evidence.authority_digest,
            verifier_identity=evidence.verifier_identity,
            expires_at=evidence.expires_at,
            external_verifier_passed=True,
            independent_reproduction=True,
            freshness_pass=True,
        )
        external = database.consolidate_patterns()

    assert gate_only["repair_patterns"] == 0
    assert external["repair_patterns"] == 1


def test_state_db_failed_episode_becomes_explicit_anti_pattern(tmp_path) -> None:
    with UnifiedStateDB(tmp_path) as database:
        database.record_episode(
            episode_id="failed-repair",
            task_id="failed",
            traceback_signature="G3 failed",
            diff_hash="f" * 64,
            outcome="G3:failed",
            gate_verified=True,
            success=False,
        )
        result = database.consolidate_patterns()

    assert result["anti_patterns"] == 1
