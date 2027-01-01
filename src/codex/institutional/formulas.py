"""Source-preserving formula registry and fail-closed structural evaluation."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping, Sequence


class FormulaState(str):
    """Tri-state for formula evaluation results."""

    PASS = "PASS"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class FormulaEntry:
    """One immutable formula registry entry with source and normalized text."""

    formula_id: str
    name: str
    latex: str
    source_expression: str
    symbols: tuple[str, ...]
    conditions: str
    metadata_ref: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not re.fullmatch(r"RD4-F\d{3}", self.formula_id):
            raise ValueError("invalid formula ID")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("formula name is required")
        if not isinstance(self.latex, str) or not self.latex:
            raise ValueError("normalized formula text is required")
        if not isinstance(self.source_expression, str) or not self.source_expression:
            raise ValueError("source expression is required")
        if not isinstance(self.conditions, str) or not self.conditions:
            raise ValueError("formula conditions are required")
        object.__setattr__(self, "symbols", tuple(sorted(set(self.symbols))))
        object.__setattr__(self, "metadata", copy.deepcopy(dict(self.metadata)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.formula_id,
            "name": self.name,
            "latex": self.latex,
            "source_expression": self.source_expression,
            "symbols": list(self.symbols),
            "conditions": self.conditions,
            "metadata_ref": self.metadata_ref,
            "metadata": copy.deepcopy(dict(self.metadata)),
        }


@dataclass(frozen=True, slots=True)
class FormulaEvaluation:
    """A bounded formula result that never grants authority."""

    formula_id: str
    state: str
    reason: str
    value: float | None = None
    calibration: str = "none"
    authority: bool = False

    def __post_init__(self) -> None:
        if not re.fullmatch(r"RD4-F\d{3}", self.formula_id):
            raise ValueError("invalid formula ID")
        if self.state not in (FormulaState.PASS, FormulaState.BLOCKED, FormulaState.UNKNOWN):
            raise ValueError("formula state must be PASS, BLOCKED, or UNKNOWN")
        if self.authority:
            raise ValueError("formula evaluation cannot grant authority")
        if self.value is not None:
            if isinstance(self.value, bool) or not math.isfinite(self.value):
                raise ValueError("formula value must be finite or absent")

    def to_dict(self) -> dict[str, Any]:
        return {
            "formula_id": self.formula_id,
            "state": self.state,
            "reason": self.reason,
            "value": self.value,
            "calibration": self.calibration,
            "authority": False,
        }


class FormulaRegistry:
    """Load and validate the 58-entry source-preserving formula asset."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        if not isinstance(data, Mapping):
            raise ValueError("formula registry must be a mapping")
        if data.get("schema") != "codex.institutional.review-formulas.v1":
            raise ValueError("unsupported formula registry schema")
        if data.get("authority") is not False:
            raise ValueError("formula registry must remain non-authorizing")
        if data.get("schema_contract", {}).get("no_runtime_evaluator") is not True:
            raise ValueError("formula registry has no runtime evaluator contract")

        formulas = data.get("formulas")
        source = data.get("source_preservation", {}).get("source_expressions")
        metadata = data.get("metadata")
        if not isinstance(formulas, list) or len(formulas) != 58:
            raise ValueError("formula registry must contain exactly 58 entries")
        if not isinstance(source, Mapping) or len(source) != 58:
            raise ValueError("source expressions must contain exactly 58 entries")
        if not isinstance(metadata, Mapping):
            raise ValueError("formula metadata is required")

        entries: list[FormulaEntry] = []
        by_id: dict[str, FormulaEntry] = {}
        by_name: dict[str, FormulaEntry] = {}
        for index, raw in enumerate(formulas, start=1):
            if not isinstance(raw, Mapping):
                raise ValueError("formula entry must be a mapping")
            formula_id = raw.get("id")
            expected_id = f"RD4-F{index:03d}"
            if formula_id != expected_id:
                raise ValueError("formula IDs must be ordered and contiguous")
            metadata_ref = raw.get("metadata_ref")
            if metadata_ref not in metadata:
                raise ValueError("formula metadata reference is unresolved")
            source_expression = source.get(formula_id)
            if not isinstance(source_expression, str) or not source_expression:
                raise ValueError("formula source expression is missing")
            if not all(isinstance(raw.get(key), str) and raw[key] for key in ("name", "latex", "conditions")):
                raise ValueError("formula entry text is incomplete")
            symbols = raw.get("symbols")
            if not isinstance(symbols, list) or not all(isinstance(symbol, str) for symbol in symbols):
                raise ValueError("formula symbols must be a string list")
            entry = FormulaEntry(
                formula_id=formula_id,
                name=raw["name"],
                latex=raw["latex"],
                source_expression=source_expression,
                symbols=tuple(symbols),
                conditions=raw["conditions"],
                metadata_ref=metadata_ref,
                metadata=metadata[metadata_ref],
            )
            if formula_id in by_id or entry.name in by_name:
                raise ValueError("formula IDs and names must be unique")
            entries.append(entry)
            by_id[formula_id] = entry
            by_name[entry.name] = entry

        if set(source) != set(by_id):
            raise ValueError("source expressions must match formula IDs")

        self._data = copy.deepcopy(dict(data))
        self._entries = tuple(entries)
        self._by_id = by_id
        self._by_name = by_name

    @classmethod
    def load(cls) -> "FormulaRegistry":
        resource = files("codex.institutional").joinpath("review-formulas.json")
        data = json.loads(resource.read_text(encoding="utf-8"))
        return cls(data)

    @classmethod
    def from_file(cls, path: str | Path) -> "FormulaRegistry":
        registry_path = Path(path)
        if registry_path.is_symlink() or not registry_path.is_file():
            raise ValueError("formula registry path is unsafe")
        data = json.loads(registry_path.read_text(encoding="utf-8"))
        return cls(data)

    @property
    def entries(self) -> tuple[FormulaEntry, ...]:
        return self._entries

    def get(self, formula_id: str) -> FormulaEntry | None:
        return self._by_id.get(formula_id)

    def get_by_name(self, name: str) -> FormulaEntry | None:
        return self._by_name.get(name)

    def source_expression(self, formula_id: str) -> str:
        entry = self.get(formula_id)
        if entry is None:
            raise KeyError(formula_id)
        return entry.source_expression

    def digest(self) -> str:
        canonical = json.dumps(
            self._data,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)


def formula_registry() -> FormulaRegistry:
    """Return a fresh, validated formula registry view."""

    return FormulaRegistry.load()


def _real_number(value: float | int | None) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def safe_ratio(
    numerator: float | int | None,
    denominator: float | int | None,
    *,
    formula_id: str = "RD4-F017",
    calibration_passed: bool = False,
    scale: str = "unknown",
) -> FormulaEvaluation:
    """Evaluate a fraction only with explicit ratio-scale calibration."""

    numerator_value = _real_number(numerator)
    denominator_value = _real_number(denominator)
    if numerator_value is None or denominator_value is None:
        return FormulaEvaluation(formula_id, FormulaState.UNKNOWN, "numerator or denominator is unknown")
    if denominator_value == 0:
        return FormulaEvaluation(formula_id, FormulaState.UNKNOWN, "zero denominator is undefined")
    if type(calibration_passed) is not bool or not calibration_passed:
        return FormulaEvaluation(formula_id, FormulaState.UNKNOWN, "ratio scale calibration is not explicit")
    if scale != "ratio":
        return FormulaEvaluation(formula_id, FormulaState.UNKNOWN, "calibration scale is not ratio")
    value = numerator_value / denominator_value
    if not math.isfinite(value):
        return FormulaEvaluation(formula_id, FormulaState.UNKNOWN, "result is not finite")
    return FormulaEvaluation(
        formula_id,
        FormulaState.PASS,
        "explicit calibrated ratio",
        value=value,
        calibration="ratio",
    )


def evaluate_ratio(
    numerator: float | int | None,
    denominator: float | int | None,
    *,
    formula_id: str = "RD4-F017",
    calibration_passed: bool = False,
    scale: str = "unknown",
) -> FormulaEvaluation:
    """Compatibility alias for safe_ratio."""

    return safe_ratio(
        numerator,
        denominator,
        formula_id=formula_id,
        calibration_passed=calibration_passed,
        scale=scale,
    )


def eligible_evidence(
    *,
    status: str | None,
    applicable: bool | None,
    bindings_current: bool | None,
    disputed: bool | None,
) -> FormulaEvaluation:
    """Apply RD4-F022 with unknown propagation and no authority grant."""

    if status is None or applicable is None or bindings_current is None or disputed is None:
        return FormulaEvaluation("RD4-F022", FormulaState.UNKNOWN, "eligible-evidence predicate is incomplete")
    if status == "UNKNOWN":
        return FormulaEvaluation("RD4-F022", FormulaState.UNKNOWN, "evidence status is unknown")
    if status == "ACTIVE" and applicable and bindings_current and not disputed:
        return FormulaEvaluation("RD4-F022", FormulaState.PASS, "all eligible-evidence predicates pass")
    return FormulaEvaluation("RD4-F022", FormulaState.BLOCKED, "one or more eligible-evidence predicates fail")


def stage_readiness(required_gates: Mapping[str, str | None]) -> FormulaEvaluation:
    """Apply RD4-F026; an empty set is never a vacuous approval."""

    if not required_gates:
        return FormulaEvaluation("RD4-F026", FormulaState.UNKNOWN, "required gate set is empty")
    if any(state is None or state == "UNKNOWN" for state in required_gates.values()):
        return FormulaEvaluation("RD4-F026", FormulaState.UNKNOWN, "one or more required gates are unknown")
    if all(state == "PASS" for state in required_gates.values()):
        return FormulaEvaluation("RD4-F026", FormulaState.PASS, "every required gate passes")
    return FormulaEvaluation("RD4-F026", FormulaState.BLOCKED, "one or more required gates are not PASS")


def admit_bearing(predicates: Mapping[str, bool | None]) -> FormulaEvaluation:
    """Apply RD4-F009; unknown predicates cannot admit a bearing."""

    if not predicates:
        return FormulaEvaluation("RD4-F009", FormulaState.UNKNOWN, "bearing predicates are empty")
    if any(value is None for value in predicates.values()):
        return FormulaEvaluation("RD4-F009", FormulaState.UNKNOWN, "one or more bearing predicates are unknown")
    if all(value is True for value in predicates.values()):
        return FormulaEvaluation("RD4-F009", FormulaState.PASS, "every bearing predicate passes")
    return FormulaEvaluation("RD4-F009", FormulaState.BLOCKED, "one or more bearing predicates fail")


def next_status(*, blockers: Sequence[str] | None, continue_cycle: bool | None) -> FormulaEvaluation:
    """Apply the RD4-F049 triage branch without global authority."""

    if blockers is None or continue_cycle is None:
        return FormulaEvaluation("RD4-F049", FormulaState.UNKNOWN, "Next status is missing blockers or continue state")
    if blockers:
        return FormulaEvaluation("RD4-F049", FormulaState.BLOCKED, "STOP_SAFELY", value=None, calibration="none")
    if continue_cycle:
        return FormulaEvaluation("RD4-F049", FormulaState.PASS, "ROTATE_AND_CONTINUE")
    return FormulaEvaluation("RD4-F049", FormulaState.PASS, "CONVERGED_FOR_AUTHORIZED_DECISION")


__all__ = [
    "FormulaEntry",
    "FormulaEvaluation",
    "FormulaRegistry",
    "FormulaState",
    "admit_bearing",
    "eligible_evidence",
    "evaluate_ratio",
    "formula_registry",
    "next_status",
    "safe_ratio",
    "stage_readiness",
]
