"""Focused tests for canonical required-check and merge-risk scheduling."""

from __future__ import annotations

from codex.autonomy.verification.policy import (
    PolicyScheduler,
    PolicyState,
    PolicyRequest,
    RequiredCheckEvidence,
)


HEAD = "e1c4a5056885e37472b2911c59ba5ef192a41a77"  # pragma: allowlist secret
BASE = "8f32d456f7385701bc0b16c58ef9e4637b8d2623"  # pragma: allowlist secret


def _request(**changes: object) -> PolicyRequest:
    values: dict[str, object] = {
        "issue_number": 5801,
        "pr_number": 5801,
        "base_branch": "0D_base_",
        "base_sha": BASE,
        "head_sha": HEAD,
        "branch_freshness": "up-to-date",
        "unresolved_review_threads": 0,
        "required_checks": RequiredCheckEvidence(
            required=("workflow execution gate",),
            passed=("workflow execution gate",),
            expected_head_sha=HEAD,
            observed_head_sha=HEAD,
        ),
        "ai_review_state": "PASS",
        "adversarial_review_state": "PASS",
        "merge_conflict": False,
        "resource_state": "PASS",
        "rollback_ready": True,
        "gate_states": {"G0": "PASS", "G5": "PASS"},
    }
    values.update(changes)
    return PolicyRequest(**values)  # type: ignore[arg-type]


def test_policy_scheduler_returns_merge_only_with_terminal_evidence() -> None:
    decision = PolicyScheduler().schedule(_request())

    assert decision.state is PolicyState.PASS
    assert decision.action == "merge"


def test_policy_scheduler_waits_for_pending_required_checks() -> None:
    request = _request(
        required_checks=RequiredCheckEvidence(
            required=("workflow execution gate",),
            pending=("workflow execution gate",),
            expected_head_sha=HEAD,
            observed_head_sha=HEAD,
        )
    )

    decision = PolicyScheduler().schedule(request)

    assert decision.state is PolicyState.WAITING
    assert decision.action == "wait"


def test_policy_scheduler_blocks_missing_failed_or_stale_checks() -> None:
    missing = PolicyScheduler().schedule(
        _request(
            required_checks=RequiredCheckEvidence(
                required=("workflow execution gate",),
                missing=("workflow execution gate",),
                expected_head_sha=HEAD,
                observed_head_sha=HEAD,
            )
        )
    )
    stale = PolicyScheduler().schedule(
        _request(
            required_checks=RequiredCheckEvidence(
                required=("workflow execution gate",),
                passed=("workflow execution gate",),
                expected_head_sha=HEAD,
                observed_head_sha=HEAD,
                stale=True,
            )
        )
    )

    assert missing.state is PolicyState.BLOCKED
    assert missing.action == "fix"
    assert stale.state is PolicyState.BLOCKED


def test_policy_scheduler_rejects_observation_only_required_check() -> None:
    evidence = RequiredCheckEvidence(
        required=("ml-slow-aggregate",),
        passed=("ml-slow-aggregate",),
        expected_head_sha=HEAD,
        observed_head_sha=HEAD,
    )

    assert evidence.state() is PolicyState.BLOCKED


def test_policy_scheduler_keeps_unknown_review_and_resource_states_unknown() -> None:
    decision = PolicyScheduler().schedule(
        _request(
            ai_review_state="UNKNOWN",
            adversarial_review_state="UNKNOWN",
            resource_state="UNKNOWN",
            rollback_ready=None,
            merge_conflict=None,
        )
    )

    assert decision.state is PolicyState.UNKNOWN
