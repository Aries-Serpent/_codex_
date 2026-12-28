"""Focused tests for the fail-closed autonomy control plane."""

from __future__ import annotations

import time

import pytest

from codex.autonomy.control_plane import (
    CircuitBreaker,
    CycleOutcome,
    GovernanceControlPlane,
    GovernanceDenied,
)


def test_governance_blocks_governance_git_and_secret_mutations(tmp_path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    plane = GovernanceControlPlane(tmp_path)

    for relative in ("governance/policy.py", ".git/config", ".env", "keys/private.pem"):
        with pytest.raises(GovernanceDenied):
            plane.validate_mutation(relative, worktree=worktree)


def test_patch_attempt_limit_is_three(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    diff = "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n"

    plane.record_patch_attempt(diff)
    plane.record_patch_attempt(diff)
    plane.record_patch_attempt(diff)
    with pytest.raises(GovernanceDenied):
        plane.record_patch_attempt(diff)


def test_change_caps_and_diff_hash(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    lines = "\n".join(f"+line-{index}" for index in range(1001))
    diff = "--- a/huge.txt\n+++ b/huge.txt\n@@ -0,0 +1,1001 @@\n" + lines
    with pytest.raises(GovernanceDenied):
        plane.record_patch_attempt(diff)

    files = "\n".join(
        f"+++ b/file-{index}.txt" for index in range(21)
    )
    with pytest.raises(GovernanceDenied):
        plane.validate_diff(files)


def test_model_and_executor_circuits_open_at_exact_thresholds() -> None:
    model = CircuitBreaker("model", failure_threshold=3, recovery_seconds=600)
    executor = CircuitBreaker("executor", failure_threshold=5, recovery_seconds=300)

    for _ in range(2):
        model.record_failure()
    assert model.state == "closed"
    model.record_failure()
    assert model.state == "open"
    assert not model.can_call()

    for _ in range(4):
        executor.record_failure()
    assert executor.state == "closed"
    executor.record_failure()
    assert executor.state == "open"


def test_half_open_allows_only_one_probe(monkeypatch) -> None:
    now = [100.0]
    circuit = CircuitBreaker("model", failure_threshold=1, recovery_seconds=10)
    circuit._clock = lambda: now[0]
    circuit.record_failure()
    now[0] = 111.0

    assert circuit.can_call()
    assert circuit.state == "half_open"
    assert not circuit.can_call()
    circuit.record_success()
    assert circuit.state == "closed"


def test_improvement_requires_strict_reduction_or_gate_advance(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    previous = CycleOutcome(failing_assertions=5, highest_passing_gate=2)

    assert plane.record_cycle(
        previous,
        CycleOutcome(failing_assertions=4, highest_passing_gate=2),
    )
    assert plane.record_cycle(
        CycleOutcome(failing_assertions=4, highest_passing_gate=2),
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
    )
    assert plane.consecutive_no_improvement == 0

    assert not plane.record_cycle(
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
    )
    assert not plane.record_cycle(
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
        CycleOutcome(failing_assertions=5, highest_passing_gate=3),
    )
    assert plane.consecutive_no_improvement == 2
    with pytest.raises(GovernanceDenied):
        plane.assert_task_within_bounds()


def test_oscillation_guard_triggers_on_second_exact_pair(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    assert not plane.record_oscillation("TypeError: bad", "a" * 64)
    assert plane.record_oscillation("TypeError: bad", "a" * 64)
