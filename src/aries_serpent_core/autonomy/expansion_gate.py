"""Deprecated compatibility facade for the canonical expansion gate."""

from codex.autonomy.governance.expansion_gate import (
    BASELINE_AP,
    BASELINE_GI,
    BASELINE_LP,
    BASELINE_Q,
    MEASURED_AUDIT_COVERAGE,
    MEASURED_DENY_RATE,
    MEASURED_GI,
    MEASURED_LP,
    MEASURED_Q,
    TARGET_GI,
    TARGET_LP,
    TARGET_Q,
    ExpansionGate,
    GateResult,
    _AUDIT_COVERAGE_THRESHOLD,
    _GI_THRESHOLD,
    _LP_THRESHOLD,
)

__all__ = ["ExpansionGate", "GateResult"]
