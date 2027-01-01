"""Focused tests for bounded candidate pools and deterministic reranking."""

from __future__ import annotations

import hashlib

import pytest

from codex.autonomy.planning.candidates import (
    Candidate,
    CandidatePool,
    CandidateState,
    candidate_score,
)


def _candidate(
    provider: str,
    model: str,
    diff_text: str,
    *,
    apply_state: CandidateState = CandidateState.PASS,
    admissibility_state: CandidateState = CandidateState.PASS,
    review_state: CandidateState = CandidateState.PASS,
    resource_usage_known: bool = True,
) -> Candidate:
    return Candidate(
        provider_id=provider,
        model_id=model,
        base_sha="e1c4a5056885e37472b2911c59ba5ef192a41a77",  # pragma: allowlist secret
        diff_text=diff_text,
        diff_hash=hashlib.sha256(diff_text.encode("utf-8")).hexdigest(),
        changed_files=("src/codex/autonomy/control_plane.py",),
        changed_lines=10,
        localization_evidence=("control_plane: AuthorizationSnapshot",),
        route=("tests/autonomy/test_dual_mode_control_plane.py",),
        test_list=("tests/autonomy/test_dual_mode_control_plane.py",),
        resource_usage_known=resource_usage_known,
        resource_usage={"prompt_tokens": 100, "wall_seconds": 1},
        apply_state=apply_state,
        admissibility_state=admissibility_state,
        review_state=review_state,
    )


def test_candidate_pool_is_limited_to_three_distinct_diffs() -> None:
    pool = CandidatePool()
    pool.add(_candidate("provider-a", "model-a", "diff-a"))
    pool.add(_candidate("provider-b", "model-b", "diff-b"))
    pool.add(_candidate("provider-c", "model-c", "diff-c"))

    assert len(pool) == 3
    with pytest.raises(ValueError, match="at most three"):
        pool.add(_candidate("provider-d", "model-d", "diff-d"))

    duplicate = _candidate("provider-a", "model-a", "diff-a")
    small_pool = CandidatePool()
    small_pool.add(duplicate)
    with pytest.raises(ValueError, match="already in the pool"):
        small_pool.add(duplicate)


def test_candidate_reranking_is_deterministic_and_never_selects_unknown() -> None:
    pool = CandidatePool()
    pool.add(_candidate("provider-b", "model-b", "diff-b"))
    pool.add(_candidate("provider-a", "model-a", "diff-a", review_state=CandidateState.UNKNOWN))
    pool.add(_candidate("provider-c", "model-c", "diff-c", admissibility_state=CandidateState.BLOCKED))

    first = pool.rerank()
    second = pool.rerank()

    assert tuple(item.to_dict() for item in first) == tuple(item.to_dict() for item in second)
    assert first[0].state is CandidateState.BLOCKED or first[0].state is CandidateState.PASS
    assert pool.select() is None or pool.select().state is CandidateState.PASS


def test_candidate_score_rejects_unknown_resource_or_diff_identity() -> None:
    unknown_resource = _candidate(
        "provider-a",
        "model-a",
        "diff-a",
        resource_usage_known=False,
    )
    mismatched = _candidate("provider-b", "model-b", "diff-b")

    assert candidate_score(unknown_resource).state is CandidateState.UNKNOWN

    object.__setattr__(mismatched, "diff_hash", "f" * 64)
    assert candidate_score(mismatched).state is CandidateState.UNKNOWN


def test_candidate_score_passes_only_complete_evidence() -> None:
    candidate = _candidate("provider-a", "model-a", "diff-a")

    score = candidate_score(candidate)

    assert score.state is CandidateState.PASS
    assert score.score is not None
    assert score.score > 0
