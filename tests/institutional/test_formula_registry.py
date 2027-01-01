"""Focused tests for source-preserving formula registry behavior."""

from __future__ import annotations

from codex.institutional.formulas import (
    FormulaRegistry,
    FormulaState,
    admit_bearing,
    eligible_evidence,
    safe_ratio,
    stage_readiness,
)


def test_formula_registry_loads_all_58_entries_with_source_expressions() -> None:
    registry = FormulaRegistry.load()

    assert len(registry.entries) == 58
    assert [entry.formula_id for entry in registry.entries] == [
        f"RD4-F{index:03d}" for index in range(1, 59)
    ]
    assert registry.get("RD4-F001") is not None
    assert registry.get_by_name("findings") is not None
    assert registry.source_expression("RD4-F001") == r"\mathcal F_n=Findings(\mathcal G_n)"
    assert registry.to_dict()["authority"] is False
    assert len(registry.digest()) == 64


def test_safe_ratio_propagates_unknown_and_zero_denominator() -> None:
    unknown = safe_ratio(None, 2)
    uncalibrated = safe_ratio(1, 2)
    zero = safe_ratio(1, 0)

    assert unknown.state is FormulaState.UNKNOWN
    assert uncalibrated.state is FormulaState.UNKNOWN
    assert zero.state is FormulaState.UNKNOWN
    assert zero.reason == "zero denominator is undefined"


def test_safe_ratio_requires_explicit_ratio_calibration() -> None:
    result = safe_ratio(
        1,
        2,
        formula_id="RD4-F017",
        calibration_passed=True,
        scale="ratio",
    )

    assert result.state is FormulaState.PASS
    assert result.value == 0.5
    assert result.calibration == "ratio"
    assert result.authority is False


def test_stage_readiness_never_treats_empty_or_unknown_as_pass() -> None:
    empty = stage_readiness({})
    unknown = stage_readiness({"G0": "UNKNOWN", "G1": "PASS"})
    passed = stage_readiness({"G0": "PASS", "G1": "PASS"})

    assert empty.state is FormulaState.UNKNOWN
    assert unknown.state is FormulaState.UNKNOWN
    assert passed.state is FormulaState.PASS


def test_eligible_evidence_requires_all_explicit_predicates() -> None:
    unknown = eligible_evidence(
        status="ACTIVE",
        applicable=None,
        bindings_current=True,
        disputed=False,
    )
    passed = eligible_evidence(
        status="ACTIVE",
        applicable=True,
        bindings_current=True,
        disputed=False,
    )

    assert unknown.state is FormulaState.UNKNOWN
    assert passed.state is FormulaState.PASS


def test_bearing_admission_rejects_unknown_and_partial_predicates() -> None:
    unknown = admit_bearing({"trigger": True, "bounded": None})
    blocked = admit_bearing({"trigger": True, "bounded": False})

    assert unknown.state is FormulaState.UNKNOWN
    assert blocked.state is FormulaState.BLOCKED
