"""Focused tests for candidate/review provider isolation and exact-SHA binding."""

from __future__ import annotations

import pytest

from codex.autonomy.provider import CandidateProvider, MockGenerationProvider
from codex.autonomy.review import (
    IndependentReviewAdapter,
    ProviderIsolationPair,
    ProviderLaneIsolation,
    ReviewIdentity,
    ReviewState,
    scrub_review_text,
)


def test_mock_generation_provider_satisfies_candidate_protocol() -> None:
    provider = MockGenerationProvider('{"diff":"--- a/a.txt\\n+++ b/a.txt\\n"}')

    assert isinstance(provider, CandidateProvider)
    assert provider.provider_name == "mock"


def test_provider_isolation_pair_requires_distinct_lanes() -> None:
    candidate = ProviderLaneIsolation(
        lane="candidate",
        provider_id="candidate-provider",
        model_id="candidate-model",
        credential_source="CODEX_BACKUP_KEY",
        worktree="/tmp/candidate-worktree",
        timeout_seconds=60,
    )
    review = ProviderLaneIsolation(
        lane="review",
        provider_id="review-provider",
        model_id="review-model",
        credential_source="COPILOT_REVIEW_TOKEN",
        worktree="/tmp/review-worktree",
        timeout_seconds=90,
    )

    pair = ProviderIsolationPair(candidate=candidate, review=review)

    assert pair.candidate.lane == "candidate"
    assert pair.review.lane == "review"
    assert len(pair.digest()) == 64


def test_provider_isolation_pair_rejects_shared_worktree() -> None:
    candidate = ProviderLaneIsolation(
        lane="candidate",
        provider_id="candidate-provider",
        model_id="candidate-model",
        credential_source="CODEX_MASTER_KEY",
        worktree="/tmp/shared",
        timeout_seconds=60,
    )
    review = ProviderLaneIsolation(
        lane="review",
        provider_id="review-provider",
        model_id="review-model",
        credential_source="COPILOT_REVIEW_TOKEN",
        worktree="/tmp/shared",
        timeout_seconds=90,
    )

    with pytest.raises(ValueError, match="separate worktrees"):
        ProviderIsolationPair(candidate=candidate, review=review)


def test_independent_review_binding_rejects_diff_or_head_drift() -> None:
    head = "e1c4a5056885e37472b2911c59ba5ef192a41a77"  # pragma: allowlist secret
    identity = ReviewIdentity(
        repository="Aries-Serpent/_codex_",
        base_sha="8f32d456f7385701bc0b16c58ef9e4637b8d2623",  # pragma: allowlist secret
        head_sha=head,
        candidate_sha=head,
        diff_hash="a" * 64,
        pr_number=5801,
    )
    lane = ProviderLaneIsolation(
        lane="review",
        provider_id="review-provider",
        model_id="review-model",
        credential_source="COPILOT_REVIEW_TOKEN",
        worktree="/tmp/review-worktree",
        timeout_seconds=90,
    )
    adapter = IndependentReviewAdapter(lane)

    diff_drift = adapter.review(identity, {"head_sha": head, "diff_hash": "b" * 64})
    head_drift = adapter.review(identity, {"head_sha": "b" * 40, "diff_hash": "a" * 64})

    assert diff_drift.state is ReviewState.BLOCKED
    assert head_drift.state is ReviewState.BLOCKED


def test_independent_review_unavailable_or_pass_is_explicit() -> None:
    head = "e1c4a5056885e37472b2911c59ba5ef192a41a77"  # pragma: allowlist secret
    identity = ReviewIdentity(
        repository="Aries-Serpent/_codex_",
        base_sha="8f32d456f7385701bc0b16c58ef9e4637b8d2623",  # pragma: allowlist secret
        head_sha=head,
        candidate_sha=head,
        diff_hash="a" * 64,
    )
    lane = ProviderLaneIsolation(
        lane="review",
        provider_id="review-provider",
        model_id="review-model",
        credential_source="COPILOT_REVIEW_TOKEN",
        worktree="/tmp/review-worktree",
        timeout_seconds=90,
    )
    unavailable = IndependentReviewAdapter(lane)

    unknown = unavailable.review(identity, {"head_sha": head, "diff_hash": "a" * 64})

    passed = IndependentReviewAdapter(
        lane,
        callback=lambda _identity, _payload: {
            "state": "PASS",
            "blocking_findings": 0,
            "findings": [],
        },
    ).review(identity, {"head_sha": head, "diff_hash": "a" * 64})

    assert unknown.state is ReviewState.UNKNOWN
    assert passed.state is ReviewState.PASS


def test_review_secret_text_is_redacted() -> None:
    scrubbed = scrub_review_text("Authorization: Bearer ghp_abc12345")

    assert "ghp_abc12345" not in scrubbed
    assert "[REDACTED]" in scrubbed
