"""Bounded candidate pools and deterministic, evidence-ranked reranking."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Mapping, Sequence


class CandidateState(str, Enum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class Candidate:
    """Immutable, diff-bound candidate for one bounded patch attempt."""

    provider_id: str
    model_id: str
    base_sha: str
    diff_text: str
    diff_hash: str
    changed_files: tuple[str, ...]
    changed_lines: int
    localization_evidence: tuple[str, ...] = ()
    route: tuple[str, ...] = ()
    test_list: tuple[str, ...] = ()
    resource_usage_known: bool = False
    apply_state: CandidateState = CandidateState.UNKNOWN
    admissibility_state: CandidateState = CandidateState.UNKNOWN
    review_state: CandidateState = CandidateState.UNKNOWN
    resource_usage: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id:
            raise ValueError("candidate provider identity is required")
        if not isinstance(self.model_id, str) or not self.model_id:
            raise ValueError("candidate model identity is required")
        if not re.fullmatch(r"[0-9a-f]{40}", self.base_sha):
            raise ValueError("candidate base SHA must be an exact 40-character SHA")
        if not isinstance(self.diff_text, str) or not self.diff_text:
            raise ValueError("candidate diff text is required")
        if not re.fullmatch(r"[0-9a-f]{64}", self.diff_hash):
            raise ValueError("candidate diff hash must be SHA-256")
        if isinstance(self.changed_lines, bool) or not isinstance(self.changed_lines, int) or self.changed_lines < 0:
            raise ValueError("candidate changed line count is invalid")
        if len(self.changed_files) > 20:
            raise ValueError("candidate exceeds the 20-file limit")
        if self.changed_lines > 1000:
            raise ValueError("candidate exceeds the 1,000-line limit")
        for state_name in ("apply_state", "admissibility_state", "review_state"):
            state = getattr(self, state_name)
            if not isinstance(state, CandidateState):
                raise ValueError(f"candidate {state_name} must be PASS, BLOCKED, or UNKNOWN")
        object.__setattr__(self, "changed_files", tuple(sorted(set(self.changed_files))))
        object.__setattr__(
            self,
            "localization_evidence",
            tuple(sorted(set(item for item in self.localization_evidence if item))),
        )
        object.__setattr__(self, "route", tuple(sorted(set(self.route))))
        object.__setattr__(self, "test_list", tuple(sorted(set(self.test_list))))
        object.__setattr__(self, "resource_usage", dict(self.resource_usage))

    @property
    def diff_hash_consistent(self) -> bool:
        return hashlib.sha256(self.diff_text.encode("utf-8")).hexdigest() == self.diff_hash

    def to_dict(self) -> dict[str, object]:
        return {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "base_sha": self.base_sha,
            "diff_hash": self.diff_hash,
            "diff_hash_consistent": self.diff_hash_consistent,
            "changed_files": list(self.changed_files),
            "changed_lines": self.changed_lines,
            "localization_evidence": list(self.localization_evidence),
            "route": list(self.route),
            "test_list": list(self.test_list),
            "resource_usage_known": self.resource_usage_known,
            "resource_usage": dict(self.resource_usage),
            "apply_state": self.apply_state.value,
            "admissibility_state": self.admissibility_state.value,
            "review_state": self.review_state.value,
        }


@dataclass(frozen=True, slots=True)
class CandidateScore:
    candidate: Candidate
    state: CandidateState
    score: int | None
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate": self.candidate.to_dict(),
            "state": self.state.value,
            "score": self.score,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class CandidateRanking:
    rank: int
    candidate: Candidate
    state: CandidateState
    score: int | None
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "rank": self.rank,
            "candidate": self.candidate.to_dict(),
            "state": self.state.value,
            "score": self.score,
            "reason": self.reason,
        }


def candidate_score(candidate: Candidate) -> CandidateScore:
    """Compute one deterministic ordinal score without unknown-to-pass conversion."""

    if candidate.apply_state is CandidateState.BLOCKED:
        return CandidateScore(candidate, CandidateState.BLOCKED, None, "candidate apply check is BLOCKED")
    if candidate.admissibility_state is CandidateState.BLOCKED:
        return CandidateScore(candidate, CandidateState.BLOCKED, None, "candidate admissibility is BLOCKED")
    if candidate.review_state is CandidateState.BLOCKED:
        return CandidateScore(candidate, CandidateState.BLOCKED, None, "candidate review state is BLOCKED")
    if not candidate.diff_hash_consistent:
        return CandidateScore(candidate, CandidateState.UNKNOWN, None, "candidate diff hash is inconsistent")
    if candidate.changed_lines > 1000 or len(candidate.changed_files) > 20:
        return CandidateScore(candidate, CandidateState.BLOCKED, None, "candidate exceeds repository change caps")
    if not candidate.localization_evidence:
        return CandidateScore(candidate, CandidateState.UNKNOWN, None, "candidate localization evidence is unknown")
    if not candidate.resource_usage_known:
        return CandidateScore(candidate, CandidateState.UNKNOWN, None, "candidate resource usage is unknown")
    if candidate.apply_state is CandidateState.UNKNOWN:
        return CandidateScore(candidate, CandidateState.UNKNOWN, None, "candidate apply state is UNKNOWN")
    if candidate.admissibility_state is CandidateState.UNKNOWN:
        return CandidateScore(candidate, CandidateState.UNKNOWN, None, "candidate admissibility is UNKNOWN")
    if candidate.review_state is CandidateState.UNKNOWN:
        return CandidateScore(candidate, CandidateState.UNKNOWN, None, "candidate review state is UNKNOWN")

    score = (
        10_000
        - len(candidate.changed_files) * 100
        - candidate.changed_lines * 10
        - len(candidate.provider_id) * 2
        - len(candidate.model_id) * 2
    )
    return CandidateScore(candidate, CandidateState.PASS, score, "candidate is admissible, applicable, and bounded")


def rerank_candidates(candidates: Sequence[Candidate]) -> tuple[CandidateRanking, ...]:
    """Deterministically rank candidates; unknown evidence remains non-selected."""

    scored = [candidate_score(candidate) for candidate in candidates]

    def sort_key(scored_candidate: CandidateScore) -> tuple[int, int, int, str, str, str]:
        candidate = scored_candidate.candidate
        state_rank = {
            CandidateState.PASS: 0,
            CandidateState.BLOCKED: 1,
            CandidateState.UNKNOWN: 2,
        }[scored_candidate.state]
        score = scored_candidate.score if scored_candidate.score is not None else -1
        return (
            state_rank,
            -score,
            len(candidate.changed_files),
            len(candidate.provider_id) + len(candidate.model_id),
            candidate.diff_hash,
            candidate.provider_id,
        )

    ordered = sorted(scored, key=sort_key)
    return tuple(
        CandidateRanking(
            rank=index,
            candidate=scored_candidate.candidate,
            state=scored_candidate.state,
            score=scored_candidate.score,
            reason=scored_candidate.reason,
        )
        for index, scored_candidate in enumerate(ordered, start=1)
    )


class CandidatePool:
    """A bounded pool containing at most three distinct candidate diffs."""

    def __init__(
        self,
        candidates: Iterable[Candidate] | None = None,
        *,
        max_candidates: int = 3,
    ) -> None:
        if isinstance(max_candidates, bool) or not isinstance(max_candidates, int):
            raise ValueError("candidate pool limit must be an integer")
        if max_candidates != 3:
            raise ValueError("candidate pool limit must remain bounded at three")
        self.max_candidates = max_candidates
        self._candidates: list[Candidate] = []
        if candidates is not None:
            for candidate in candidates:
                self.add(candidate)

    def __len__(self) -> int:
        return len(self._candidates)

    def __iter__(self):
        return iter(tuple(self._candidates))

    @property
    def candidates(self) -> tuple[Candidate, ...]:
        return tuple(self._candidates)

    def add(self, candidate: Candidate) -> None:
        if not isinstance(candidate, Candidate):
            raise TypeError("candidate pool accepts Candidate objects only")
        if len(self._candidates) >= self.max_candidates:
            raise ValueError("candidate pool is full; at most three candidates are allowed")
        if any(existing.diff_hash == candidate.diff_hash for existing in self._candidates):
            raise ValueError("candidate diff hash is already in the pool")
        self._candidates.append(candidate)

    def rerank(self) -> tuple[CandidateRanking, ...]:
        return rerank_candidates(tuple(self._candidates))

    def select(self) -> CandidateRanking | None:
        ranking = self.rerank()
        if not ranking:
            return None
        selected = ranking[0]
        return selected if selected.state is CandidateState.PASS else None


__all__ = [
    "Candidate",
    "CandidatePool",
    "CandidateRanking",
    "CandidateScore",
    "CandidateState",
    "candidate_score",
    "rerank_candidates",
]
