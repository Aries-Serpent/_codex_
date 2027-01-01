"""Canonical policy/risk scheduling for exact-SHA repository publication."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping


_SHA_RE = re.compile(r"[0-9a-f]{40}")
_OBSERVATION_ONLY = {
    "ml-slow-aggregate",
    "ml components test suite",
    "copilot",
}
_OBSERVATION_PREFIXES = (
    "test-ml-components",
    "integration-shard",
    "coverage-shard",
)


class PolicyState(str, Enum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    WAITING = "WAITING"
    UNKNOWN = "UNKNOWN"


def is_observation_only_check(name: str) -> bool:
    normalized = name.strip().lower()
    return normalized in _OBSERVATION_ONLY or any(
        normalized.startswith(prefix) for prefix in _OBSERVATION_PREFIXES
    )


@dataclass(frozen=True, slots=True)
class RequiredCheckEvidence:
    """Exact-head required-check reconciliation with no observation-only credit."""

    required: tuple[str, ...]
    passed: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    observation_only: tuple[str, ...] = ()
    expected_head_sha: str = ""
    observed_head_sha: str = ""
    stale: bool = False

    def __post_init__(self) -> None:
        required = tuple(sorted(set(name.strip() for name in self.required if name.strip())))
        passed = tuple(sorted(set(name.strip() for name in self.passed if name.strip())))
        pending = tuple(sorted(set(name.strip() for name in self.pending if name.strip())))
        failed = tuple(sorted(set(name.strip() for name in self.failed if name.strip())))
        missing = tuple(sorted(set(name.strip() for name in self.missing if name.strip())))
        observation_only = tuple(sorted(set(name.strip() for name in self.observation_only if name.strip())))
        object.__setattr__(self, "required", required)
        object.__setattr__(self, "passed", passed)
        object.__setattr__(self, "pending", pending)
        object.__setattr__(self, "failed", failed)
        object.__setattr__(self, "missing", missing)
        object.__setattr__(self, "observation_only", observation_only)
        if any(is_observation_only_check(name) for name in required):
            observation_only_names = tuple(
                sorted(set(observation_only + tuple(name for name in required if is_observation_only_check(name))))
            )
            object.__setattr__(self, "observation_only", observation_only_names)
        if not required:
            raise ValueError("required-check evidence requires at least one required check")
        for field_name in ("expected_head_sha", "observed_head_sha"):
            value = getattr(self, field_name)
            if value and not _SHA_RE.fullmatch(value):
                raise ValueError(f"required-check {field_name} must be a 40-character SHA")

    def state(self) -> PolicyState:
        observation_names = set(self.observation_only)
        effective_required = tuple(name for name in self.required if name not in observation_names)
        if not effective_required:
            return PolicyState.BLOCKED
        if self.stale:
            return PolicyState.BLOCKED
        if (
            self.expected_head_sha
            and self.observed_head_sha
            and self.expected_head_sha != self.observed_head_sha
        ):
            return PolicyState.BLOCKED
        if self.failed or self.missing:
            return PolicyState.BLOCKED
        if self.pending:
            return PolicyState.WAITING
        if set(effective_required).issubset(set(self.passed)):
            return PolicyState.PASS
        return PolicyState.UNKNOWN

    def to_dict(self) -> dict[str, object]:
        return {
            "required": list(self.required),
            "passed": list(self.passed),
            "pending": list(self.pending),
            "failed": list(self.failed),
            "missing": list(self.missing),
            "observation_only": list(self.observation_only),
            "expected_head_sha": self.expected_head_sha,
            "observed_head_sha": self.observed_head_sha,
            "stale": self.stale,
            "state": self.state().value,
        }


@dataclass(frozen=True, slots=True)
class PolicyRequest:
    """Supplied evidence for one repository publication policy decision."""

    issue_number: int | None
    pr_number: int | None
    base_branch: str
    base_sha: str
    head_sha: str
    branch_freshness: str | None = None
    unresolved_review_threads: int = 0
    required_checks: RequiredCheckEvidence | None = None
    ai_review_state: str | None = None
    adversarial_review_state: str | None = None
    merge_conflict: bool | None = None
    resource_state: str | None = None
    rollback_ready: bool | None = None
    gate_states: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name, value in (("issue_number", self.issue_number), ("pr_number", self.pr_number)):
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                    raise ValueError(f"policy {field_name} must be positive")
        if not isinstance(self.base_branch, str) or not self.base_branch:
            raise ValueError("policy base branch is required")
        for field_name in ("base_sha", "head_sha"):
            value = getattr(self, field_name)
            if not _SHA_RE.fullmatch(value):
                raise ValueError(f"policy {field_name} must be an exact 40-character SHA")
        if isinstance(self.unresolved_review_threads, bool) or not isinstance(self.unresolved_review_threads, int):
            raise ValueError("policy unresolved review thread count is invalid")
        if self.unresolved_review_threads < 0:
            raise ValueError("policy unresolved review thread count is negative")
        object.__setattr__(self, "gate_states", dict(self.gate_states))


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    state: PolicyState
    action: str
    reasons: tuple[str, ...]
    request_digest: str

    def to_dict(self) -> dict[str, object]:
        return {
            "state": self.state.value,
            "action": self.action,
            "reasons": list(self.reasons),
            "request_digest": self.request_digest,
        }


class PolicyScheduler:
    """One deterministic required-check and merge-risk reconciliation."""

    def _request_digest(self, request: PolicyRequest) -> str:
        payload = {
            "issue_number": request.issue_number,
            "pr_number": request.pr_number,
            "base_branch": request.base_branch,
            "base_sha": request.base_sha,
            "head_sha": request.head_sha,
            "branch_freshness": request.branch_freshness,
            "unresolved_review_threads": request.unresolved_review_threads,
            "required_checks": request.required_checks.to_dict() if request.required_checks else None,
            "ai_review_state": request.ai_review_state,
            "adversarial_review_state": request.adversarial_review_state,
            "merge_conflict": request.merge_conflict,
            "resource_state": request.resource_state,
            "rollback_ready": request.rollback_ready,
            "gate_states": dict(sorted(request.gate_states.items())),
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _evidence_state(value: str | None) -> PolicyState:
        if value is None:
            return PolicyState.UNKNOWN
        normalized = str(value).strip().upper()
        if normalized in {"PASS", "PASSED", "SUCCESS", "MERGE"}:
            return PolicyState.PASS
        if normalized in {"BLOCK", "BLOCKED", "FAIL", "FAILED", "REJECTED"}:
            return PolicyState.BLOCKED
        if normalized in {"WAIT", "WAITING", "PENDING", "QUEUED"}:
            return PolicyState.WAITING
        if normalized in {"UNKNOWN", "NOT_ASSURED", "NOT_RUN"}:
            return PolicyState.UNKNOWN
        return PolicyState.UNKNOWN

    def schedule(self, request: PolicyRequest) -> PolicyDecision:
        reasons: list[str] = []
        hard_blocked = False
        waiting = False
        unknown = False
        digest = self._request_digest(request)

        if request.pr_number is None:
            hard_blocked = True
            reasons.append("active PR number is unavailable")
        if request.issue_number is None:
            hard_blocked = True
            reasons.append("issue identity is unavailable")

        if request.branch_freshness is None:
            unknown = True
            reasons.append("branch freshness is unknown")
        else:
            freshness = request.branch_freshness.strip().lower()
            if freshness not in {"identical", "ahead", "even", "clean", "up-to-date", "unknown", "unavailable"}:
                hard_blocked = True
                reasons.append("branch freshness is not terminal clean")
            elif freshness in {"unknown", "unavailable"}:
                unknown = True
                reasons.append("branch freshness is unknown")

        if request.unresolved_review_threads > 0:
            hard_blocked = True
            reasons.append("unresolved review threads remain")

        if request.merge_conflict is True:
            hard_blocked = True
            reasons.append("merge conflict remains")
        elif request.merge_conflict is None:
            unknown = True
            reasons.append("merge conflict state is unknown")

        resource_state = self._evidence_state(request.resource_state)
        if resource_state is PolicyState.BLOCKED:
            hard_blocked = True
            reasons.append("resource state is blocked")
        elif resource_state is PolicyState.UNKNOWN:
            unknown = True
            reasons.append("resource state is unknown")

        if request.rollback_ready is False:
            hard_blocked = True
            reasons.append("rollback readiness is false")
        elif request.rollback_ready is None:
            unknown = True
            reasons.append("rollback readiness is unknown")

        for lane_name, lane_state in (
            ("AI review", request.ai_review_state),
            ("adversarial review", request.adversarial_review_state),
        ):
            state = self._evidence_state(lane_state)
            if state is PolicyState.BLOCKED:
                hard_blocked = True
                reasons.append(f"{lane_name} is blocked")
            elif state is PolicyState.UNKNOWN:
                unknown = True
                reasons.append(f"{lane_name} is unknown")
            elif state is PolicyState.WAITING:
                waiting = True
                reasons.append(f"{lane_name} is waiting")

        for gate_name, gate_state in sorted(request.gate_states.items()):
            state = self._evidence_state(gate_state)
            if state is PolicyState.BLOCKED:
                hard_blocked = True
                reasons.append(f"gate {gate_name} is blocked")
            elif state is PolicyState.UNKNOWN:
                unknown = True
                reasons.append(f"gate {gate_name} is unknown")
            elif state is PolicyState.WAITING:
                waiting = True
                reasons.append(f"gate {gate_name} is waiting")

        if request.required_checks is not None:
            check_state = request.required_checks.state()
            if check_state is PolicyState.WAITING:
                waiting = True
                reasons.append("required checks are pending")
            elif check_state is PolicyState.BLOCKED:
                hard_blocked = True
                reasons.append("required checks are missing, failed, stale, or observation-only")
            elif check_state is PolicyState.UNKNOWN:
                unknown = True
                reasons.append("required-check evidence is unknown")

        if hard_blocked:
            state = PolicyState.BLOCKED
            action = "stop" if request.merge_conflict is True else "fix"
        elif waiting:
            state = PolicyState.WAITING
            action = "wait"
        elif unknown:
            state = PolicyState.UNKNOWN
            action = "stop"
        else:
            state = PolicyState.PASS
            action = "merge"

        return PolicyDecision(state, action, tuple(dict.fromkeys(reasons)), digest)

    def reconcile(self, request: PolicyRequest) -> PolicyDecision:
        return self.schedule(request)

    @classmethod
    def from_merge_gate_payload(cls, payload: Mapping[str, object]) -> "PolicyDecision":
        """Adapt a supplied copilot_merge_gate payload without live service calls."""

        pr_number = payload.get("pr_number")
        issue_number = payload.get("issue_number")
        base_sha = str(payload.get("base_sha") or "")
        head_sha = str(payload.get("head_sha") or "")
        base_branch = str(payload.get("base_branch") or "0D_base_")
        if not isinstance(pr_number, int):
            pr_number = None
        if not isinstance(issue_number, int):
            issue_number = None

        required_payload = payload.get("required_checks") or payload.get("required_check") or {}
        if not isinstance(required_payload, Mapping):
            required_payload = {}
        required = tuple(str(name) for name in required_payload.get("required", ()) if str(name))
        passed = tuple(str(name) for name in required_payload.get("passed_names", ()) if str(name))
        pending = tuple(str(name) for name in required_payload.get("pending_names", ()) if str(name))
        failed = tuple(str(name) for name in required_payload.get("failed_names", ()) if str(name))
        missing = tuple(str(name) for name in required_payload.get("missing", ()) if str(name))
        stale = required_payload.get("stale") is True

        checks = None
        if required:
            checks = RequiredCheckEvidence(
                required=required,
                passed=passed,
                pending=pending,
                failed=failed,
                missing=missing,
                expected_head_sha=head_sha,
                observed_head_sha=head_sha,
                stale=stale,
            )

        branch_payload = payload.get("branch_freshness")
        branch_freshness = None
        if isinstance(branch_payload, Mapping):
            branch_freshness = str(branch_payload.get("status") or "") or None
        elif isinstance(branch_payload, str):
            branch_freshness = branch_payload

        unresolved = payload.get("unresolved_review_threads", 0)
        if isinstance(unresolved, bool) or not isinstance(unresolved, int):
            unresolved = 0

        ai_review = payload.get("ai_review")
        adversarial_review = payload.get("adversarial_review")
        ai_state = str(ai_review.get("reason") if isinstance(ai_review, Mapping) else ai_review or "UNKNOWN")
        adv_state = str(adversarial_review.get("reason") if isinstance(adversarial_review, Mapping) else adversarial_review or "UNKNOWN")

        merge_conflict = payload.get("merge_conflict")
        if not isinstance(merge_conflict, bool):
            merge_conflict = None
        resource_state = str(payload.get("resource_state") or "UNKNOWN")
        rollback_ready = payload.get("rollback_ready")
        if not isinstance(rollback_ready, bool):
            rollback_ready = None

        gate_payload = payload.get("gate_states")
        gate_states = dict(gate_payload) if isinstance(gate_payload, Mapping) else {}

        return cls().schedule(
            PolicyRequest(
                issue_number=issue_number,
                pr_number=pr_number,
                base_branch=base_branch,
                base_sha=base_sha,
                head_sha=head_sha,
                branch_freshness=branch_freshness,
                unresolved_review_threads=unresolved,
                required_checks=checks,
                ai_review_state=ai_state,
                adversarial_review_state=adv_state,
                merge_conflict=merge_conflict,
                resource_state=resource_state,
                rollback_ready=rollback_ready,
                gate_states=gate_states,
            )
        )


__all__ = [
    "PolicyDecision",
    "PolicyRequest",
    "PolicyScheduler",
    "PolicyState",
    "RequiredCheckEvidence",
    "is_observation_only_check",
]
