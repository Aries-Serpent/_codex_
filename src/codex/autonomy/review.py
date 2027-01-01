"""Independent provider/review lane isolation with exact-SHA review binding."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Mapping, Protocol


class ReviewState(str, Enum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


_SECRET_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9]+|AKIA[A-Z0-9]{16}|Bearer\s+[A-Za-z0-9._~-]+)",
    re.IGNORECASE,
)
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def scrub_review_text(value: str) -> str:
    """Redact secret-shaped text before review evidence is serialized."""

    if not isinstance(value, str):
        raise ValueError("review text must be a string")
    scrubbed = _SECRET_RE.sub("[REDACTED]", value)
    return scrubbed


@dataclass(frozen=True, slots=True)
class ProviderLaneIsolation:
    """One bounded candidate or independent-review provider lane."""

    lane: str
    provider_id: str
    model_id: str
    credential_source: str
    worktree: str
    timeout_seconds: int
    audit_state: ReviewState = ReviewState.UNKNOWN

    def __post_init__(self) -> None:
        if self.lane not in {"candidate", "review"}:
            raise ValueError("lane must be candidate or review")
        if not isinstance(self.provider_id, str) or not self.provider_id:
            raise ValueError("provider identity is required")
        if not isinstance(self.model_id, str) or not self.model_id:
            raise ValueError("model identity is required")
        if not isinstance(self.credential_source, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", self.credential_source):
            raise ValueError("credential source must be a source-name identifier")
        if _SECRET_RE.search(self.credential_source):
            raise ValueError("credential source must not contain secret material")
        if not isinstance(self.worktree, str) or not self.worktree:
            raise ValueError("lane worktree is required")
        if isinstance(self.timeout_seconds, bool) or not isinstance(self.timeout_seconds, int):
            raise ValueError("lane timeout must be an integer")
        if not 1 <= self.timeout_seconds <= 300:
            raise ValueError("lane timeout must be between 1 and 300 seconds")
        if not isinstance(self.audit_state, ReviewState):
            raise ValueError("lane audit state must be PASS, BLOCKED, or UNKNOWN")

    def to_dict(self) -> dict[str, object]:
        return {
            "lane": self.lane,
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "credential_source": self.credential_source,
            "worktree": self.worktree,
            "timeout_seconds": self.timeout_seconds,
            "audit_state": self.audit_state.value,
        }


@dataclass(frozen=True, slots=True)
class ProviderIsolationPair:
    """Candidate and review lanes that cannot share identity or worktree state."""

    candidate: ProviderLaneIsolation
    review: ProviderLaneIsolation

    def __post_init__(self) -> None:
        if self.candidate.lane != "candidate":
            raise ValueError("candidate lane is not marked candidate")
        if self.review.lane != "review":
            raise ValueError("review lane is not marked review")
        if (
            self.candidate.provider_id == self.review.provider_id
            and self.candidate.model_id == self.review.model_id
            and self.candidate.credential_source == self.review.credential_source
        ):
            raise ValueError("candidate and review lanes must be independently identified")
        if self.candidate.worktree == self.review.worktree:
            raise ValueError("candidate and review lanes must use separate worktrees")

    def digest(self) -> str:
        canonical = json.dumps(
            {"candidate": self.candidate.to_dict(), "review": self.review.to_dict()},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, object]:
        return {"candidate": self.candidate.to_dict(), "review": self.review.to_dict()}


@dataclass(frozen=True, slots=True)
class ReviewIdentity:
    """Exact repository identity required for independent review evidence."""

    repository: str
    base_sha: str
    head_sha: str
    candidate_sha: str
    diff_hash: str
    pr_number: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.repository, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository):
            raise ValueError("review repository must be owner/repository")
        for field_name in ("base_sha", "head_sha", "candidate_sha"):
            value = getattr(self, field_name)
            if not _SHA_RE.fullmatch(value):
                raise ValueError(f"review {field_name} must be an exact 40-character SHA")
        if not _SHA256_RE.fullmatch(self.diff_hash):
            raise ValueError("review diff hash must be SHA-256")
        if self.candidate_sha != self.head_sha:
            raise ValueError("review candidate SHA differs from the reviewed head SHA")
        if self.pr_number is not None:
            if isinstance(self.pr_number, bool) or not isinstance(self.pr_number, int) or self.pr_number < 1:
                raise ValueError("review PR number must be positive")

    def exact_head_matches(self, head_sha: str) -> bool:
        return bool(_SHA_RE.fullmatch(head_sha)) and head_sha == self.head_sha

    def to_dict(self) -> dict[str, object]:
        return {
            "repository": self.repository,
            "base_sha": self.base_sha,
            "head_sha": self.head_sha,
            "candidate_sha": self.candidate_sha,
            "diff_hash": self.diff_hash,
            "pr_number": self.pr_number,
        }


@dataclass(frozen=True, slots=True)
class ReviewEvidence:
    """Supplied-input independent review evidence bound to one exact identity."""

    identity: ReviewIdentity
    provider_id: str
    model_id: str
    state: ReviewState
    findings: tuple[str, ...] = ()
    blocking_findings: int = 0
    reviewed_at: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id:
            raise ValueError("review provider identity is required")
        if not isinstance(self.model_id, str) or not self.model_id:
            raise ValueError("review model identity is required")
        if not isinstance(self.state, ReviewState):
            raise ValueError("review state must be PASS, BLOCKED, or UNKNOWN")
        if isinstance(self.blocking_findings, bool) or not isinstance(self.blocking_findings, int) or self.blocking_findings < 0:
            raise ValueError("review blocking finding count is invalid")
        scrubbed = tuple(sorted(set(scrub_review_text(item) for item in self.findings if item)))
        object.__setattr__(self, "findings", scrubbed)

    def digest(self) -> str:
        canonical = json.dumps(
            self.to_dict(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, object]:
        return {
            "identity": self.identity.to_dict(),
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "state": self.state.value,
            "findings": list(self.findings),
            "blocking_findings": self.blocking_findings,
            "reviewed_at": self.reviewed_at,
        }


class ReviewAdapter(Protocol):
    """Structural protocol for an independently supplied review lane."""

    provider_id: str
    model_id: str

    def review(self, identity: ReviewIdentity, payload: Mapping[str, Any]) -> ReviewEvidence:
        ...


class IndependentReviewAdapter:
    """Execute a supplied independent-review callback without authority claims."""

    def __init__(
        self,
        lane: ProviderLaneIsolation,
        callback: Callable[[ReviewIdentity, Mapping[str, Any]], Mapping[str, Any] | ReviewEvidence] | None = None,
    ) -> None:
        if lane.lane != "review":
            raise ValueError("independent review adapter requires a review lane")
        self.lane = lane
        self.callback = callback

    @property
    def provider_id(self) -> str:
        return self.lane.provider_id

    @property
    def model_id(self) -> str:
        return self.lane.model_id

    def review(self, identity: ReviewIdentity, payload: Mapping[str, Any]) -> ReviewEvidence:
        payload_diff_hash = payload.get("diff_hash") if isinstance(payload, Mapping) else None
        payload_head_sha = payload.get("head_sha") if isinstance(payload, Mapping) else None
        if payload_diff_hash != identity.diff_hash:
            return ReviewEvidence(
                identity=identity,
                provider_id=self.provider_id,
                model_id=self.model_id,
                state=ReviewState.BLOCKED,
                findings=("review payload diff hash differs from candidate identity",),
                blocking_findings=1,
            )
        if payload_head_sha != identity.head_sha:
            return ReviewEvidence(
                identity=identity,
                provider_id=self.provider_id,
                model_id=self.model_id,
                state=ReviewState.BLOCKED,
                findings=("review payload head SHA differs from candidate identity",),
                blocking_findings=1,
            )
        if self.callback is None:
            return ReviewEvidence(
                identity=identity,
                provider_id=self.provider_id,
                model_id=self.model_id,
                state=ReviewState.UNKNOWN,
                findings=("independent review callback unavailable",),
            )
        try:
            result = self.callback(identity, payload)
        except Exception as exc:
            return ReviewEvidence(
                identity=identity,
                provider_id=self.provider_id,
                model_id=self.model_id,
                state=ReviewState.UNKNOWN,
                findings=(scrub_review_text(f"independent review callback failed: {type(exc).__name__}"),),
            )
        if isinstance(result, ReviewEvidence):
            if result.identity != identity:
                return ReviewEvidence(
                    identity=identity,
                    provider_id=self.provider_id,
                    model_id=self.model_id,
                    state=ReviewState.BLOCKED,
                    findings=("independent review evidence identity mismatch",),
                    blocking_findings=1,
                )
            return result
        state_value = str(result.get("state") or "UNKNOWN").upper()
        try:
            state = ReviewState(state_value)
        except ValueError:
            state = ReviewState.UNKNOWN
        findings_raw = result.get("findings", ())
        findings = tuple(findings_raw) if isinstance(findings_raw, (list, tuple)) else ()
        blocking = result.get("blocking_findings", 0)
        if isinstance(blocking, bool) or not isinstance(blocking, int) or blocking < 0:
            state = ReviewState.UNKNOWN
            blocking = 0
        if state is ReviewState.PASS and blocking > 0:
            state = ReviewState.BLOCKED
        return ReviewEvidence(
            identity=identity,
            provider_id=self.provider_id,
            model_id=self.model_id,
            state=state,
            findings=findings,
            blocking_findings=blocking,
            reviewed_at=str(result.get("reviewed_at") or ""),
        )


__all__ = [
    "IndependentReviewAdapter",
    "ProviderIsolationPair",
    "ProviderLaneIsolation",
    "ReviewAdapter",
    "ReviewEvidence",
    "ReviewIdentity",
    "ReviewState",
    "scrub_review_text",
]
