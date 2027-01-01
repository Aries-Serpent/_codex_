"""Deterministic G0-G5 resource verification APIs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..gates import GateResult, GateRunner

from .policy import (
    PolicyDecision,
    PolicyRequest,
    PolicyScheduler,
    PolicyState,
    RequiredCheckEvidence,
    is_observation_only_check,
)
from .resources import ResourceGuard, ResourceReport

__all__ = [
    "GateResult",
    "GateRunner",
    "PolicyDecision",
    "PolicyRequest",
    "PolicyScheduler",
    "PolicyState",
    "RequiredCheckEvidence",
    "ResourceGuard",
    "ResourceReport",
    "is_observation_only_check",
]


def __getattr__(name: str) -> Any:
    if name in {"GateResult", "GateRunner"}:
        from ..gates import GateResult, GateRunner

        return {"GateResult": GateResult, "GateRunner": GateRunner}[name]
    raise AttributeError(name)
