"""Focused tests for durable quantum-hybrid shadow/canary cutover."""

from __future__ import annotations

import time

import pytest

from orchestration.hybrid.cutover import (
    CutoverBlocked,
    CutoverStage,
    DurableHybridCutover,
)
from orchestration.hybrid.shadow_mode import ExecutionStatus, ShadowExecutor, SolverResult


def test_cutover_defaults_to_shadow_and_classical_fallback(tmp_path) -> None:
    cutover = DurableHybridCutover(tmp_path / "hybrid-cutover.json")
    state = cutover.get_state()

    assert state.stage is CutoverStage.SHADOW
    assert state.shadow_enabled is True
    assert state.feature_enabled is False
    assert state.classical_fallback is True


def test_cutover_requires_external_g5_and_policy_evidence(tmp_path) -> None:
    cutover = DurableHybridCutover(tmp_path / "hybrid-cutover.json")

    with pytest.raises(CutoverBlocked, match="external verifier"):
        cutover.promote(
            CutoverStage.ONE,
            {"g5_passed": True, "policy_passed": True},
        )


def test_cutover_advances_only_sequential_stages(tmp_path) -> None:
    synced: list[tuple[CutoverStage, bool]] = []
    cutover = DurableHybridCutover(
        tmp_path / "hybrid-cutover.json",
        feature_flag_sync=lambda stage, enabled: synced.append((stage, enabled)),
    )
    evidence = {
        "external_verifier_passed": True,
        "g5_passed": True,
        "policy_passed": True,
    }

    with pytest.raises(CutoverBlocked, match="without skips"):
        cutover.promote(CutoverStage.FIVE, evidence)

    state = cutover.promote(CutoverStage.ONE, evidence)
    assert state.stage is CutoverStage.ONE
    assert state.feature_enabled is True
    assert synced == [(CutoverStage.ONE, True)]

    state = cutover.promote(CutoverStage.FIVE, evidence)
    assert state.stage is CutoverStage.FIVE


def test_sla_breach_demotes_and_calls_classical_fallback(tmp_path) -> None:
    fallback_calls: list[bool] = []
    cutover = DurableHybridCutover(
        tmp_path / "hybrid-cutover.json",
        fallback=lambda: fallback_calls.append(True) or True,
    )

    state = cutover.record_sla_breach("success rate below 99 percent")

    assert fallback_calls == [True]
    assert state.stage is CutoverStage.SHADOW
    assert state.feature_enabled is False
    assert state.classical_fallback is True


def test_shadow_executor_returns_real_timeout(tmp_path) -> None:
    executor = ShadowExecutor(timeout_ms=20.0)

    def classical(seed=None):
        return SolverResult(
            solver_name="classical",
            status=ExecutionStatus.COMPLETED,
            quality=1.0,
            latency_ms=1.0,
            constraints_satisfied=True,
        )

    def slow_hybrid(seed=None):
        time.sleep(0.2)
        return SolverResult(
            solver_name="hybrid",
            status=ExecutionStatus.COMPLETED,
            quality=1.1,
            latency_ms=1.0,
            constraints_satisfied=True,
        )

    comparison = executor.execute_parallel(
        decision_id="timeout-test",
        classical_solver=classical,
        hybrid_solver=slow_hybrid,
        solver_params={},
    )

    assert comparison.hybrid_result.status is ExecutionStatus.TIMEOUT
