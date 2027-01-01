"""Learning admission for immutable, evidence-backed verification episodes."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Sequence, TYPE_CHECKING

if TYPE_CHECKING:
    from ..state_db import UnifiedStateDB


_SHA_RE = re.compile(r"[0-9a-f]{40}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class PromotionState(str, Enum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class PromotionEvidence:
    """Exact, external-verifier evidence required for repair promotion."""

    source_sha: str
    candidate_sha: str
    base_sha: str
    diff_hash: str
    gate_evidence_digest: str
    independent_review_digest: str
    reproduction_digest: str
    authority_digest: str
    verifier_identity: str
    expires_at: str
    all_gates_passed: bool
    independent_reproduction: bool
    freshness_pass: bool

    def __post_init__(self) -> None:
        for field_name in ("source_sha", "candidate_sha", "base_sha"):
            value = getattr(self, field_name)
            if not _SHA_RE.fullmatch(value):
                raise ValueError(f"promotion {field_name} must be an exact 40-character SHA")
        for field_name in (
            "diff_hash",
            "gate_evidence_digest",
            "independent_review_digest",
            "reproduction_digest",
            "authority_digest",
        ):
            value = getattr(self, field_name)
            if not _SHA256_RE.fullmatch(value):
                raise ValueError(f"promotion {field_name} must be SHA-256")
        if not isinstance(self.verifier_identity, str) or not self.verifier_identity:
            raise ValueError("promotion verifier identity is required")
        try:
            datetime.strptime(self.expires_at, "%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError) as exc:
            raise ValueError("promotion expiry must be a UTC Z timestamp") from exc
        for field_name in (
            "all_gates_passed",
            "independent_reproduction",
            "freshness_pass",
        ):
            if type(getattr(self, field_name)) is not bool:
                raise ValueError(f"promotion {field_name} must be boolean")

    def digest(self) -> str:
        canonical = json.dumps(
            {
                "source_sha": self.source_sha,
                "candidate_sha": self.candidate_sha,
                "base_sha": self.base_sha,
                "diff_hash": self.diff_hash,
                "gate_evidence_digest": self.gate_evidence_digest,
                "independent_review_digest": self.independent_review_digest,
                "reproduction_digest": self.reproduction_digest,
                "authority_digest": self.authority_digest,
                "verifier_identity": self.verifier_identity,
                "expires_at": self.expires_at,
                "all_gates_passed": self.all_gates_passed,
                "independent_reproduction": self.independent_reproduction,
                "freshness_pass": self.freshness_pass,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PromotionDecision:
    state: PromotionState
    action: str
    reason: str
    evidence_digest: str


class PromotionPolicy:
    """Fail-closed repair promotion policy; anti-pattern demotion is explicit."""

    def evaluate(
        self,
        evidence: PromotionEvidence,
        *,
        success: bool,
        now: datetime | None = None,
    ) -> PromotionDecision:
        if type(success) is not bool:
            raise ValueError("promotion success must be boolean")
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise ValueError("promotion clock must be timezone-aware")
        expiry = datetime.strptime(evidence.expires_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        digest = evidence.digest()
        if not success:
            return PromotionDecision(PromotionState.BLOCKED, "demote", "repair attempt failed", digest)
        if expiry <= current.astimezone(timezone.utc):
            return PromotionDecision(PromotionState.BLOCKED, "hold", "promotion evidence expired", digest)
        if not evidence.all_gates_passed:
            return PromotionDecision(PromotionState.BLOCKED, "hold", "all G0-G5 gates were not PASS", digest)
        if not evidence.independent_reproduction:
            return PromotionDecision(PromotionState.UNKNOWN, "hold", "independent reproduction evidence is missing", digest)
        if not evidence.freshness_pass:
            return PromotionDecision(PromotionState.BLOCKED, "hold", "promotion evidence is stale", digest)
        return PromotionDecision(PromotionState.PASS, "promote", "external-verifier evidence is complete", digest)


def record_verification_episode(
    database: "UnifiedStateDB",
    *,
    task_id: str,
    results: Sequence[Any],
    promotion_evidence: PromotionEvidence | None = None,
) -> bool:
    """Record and consolidate a learning episode only when every gate has evidence."""

    if not results or any(getattr(result, "evidence_path", None) is None for result in results):
        return False
    changed_files = sorted(
        {str(path) for result in results for path in getattr(result, "changed_files", ())}
    )
    status_lines = [
        f"{getattr(result, 'gate', '')}:{int(bool(getattr(result, 'passed', False)))}"
        for result in results
    ]
    diff_hash = hashlib.sha256(("\n".join(changed_files + status_lines)).encode()).hexdigest()
    success = len(results) == 6 and all(bool(getattr(result, "passed", False)) for result in results)
    final = results[-1]
    failed = next((result for result in results if not getattr(result, "passed", False)), None)
    signature = (
        str(getattr(failed, "detail", "gate failure"))
        if failed is not None
        else "G0-G5 passed"
    )
    metadata = promotion_evidence
    database.record_episode(
        episode_id=f"episode-{uuid.uuid4().hex[:16]}",
        task_id=task_id,
        traceback_signature=signature[:500],
        diff_hash=metadata.diff_hash if metadata is not None else diff_hash,
        outcome=f"{getattr(final, 'gate', 'unknown')}:{'passed' if success else 'failed'}",
        gate_verified=True,
        success=success,
        summary=f"verified gates={','.join(getattr(result, 'gate', '') for result in results)}",
        source_sha=metadata.source_sha if metadata is not None else None,
        candidate_sha=metadata.candidate_sha if metadata is not None else None,
        base_sha=metadata.base_sha if metadata is not None else None,
        gate_evidence_digest=(
            metadata.gate_evidence_digest if metadata is not None else None
        ),
        independent_review_digest=(
            metadata.independent_review_digest if metadata is not None else None
        ),
        reproduction_digest=(
            metadata.reproduction_digest if metadata is not None else None
        ),
        authority_digest=(
            metadata.authority_digest if metadata is not None else None
        ),
        verifier_identity=(
            metadata.verifier_identity if metadata is not None else None
        ),
        expires_at=metadata.expires_at if metadata is not None else None,
        external_verifier_passed=(
            bool(metadata) and PromotionPolicy().evaluate(metadata, success=success).state
            is PromotionState.PASS
        ),
        independent_reproduction=(
            metadata.independent_reproduction if metadata is not None else False
        ),
        freshness_pass=metadata.freshness_pass if metadata is not None else False,
    )
    database.consolidate_patterns()
    return True
