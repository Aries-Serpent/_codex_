"""Deterministic G0-G5 resource verification APIs."""

from __future__ import annotations

from typing import Any

from .resources import ResourceGuard, ResourceReport

__all__ = ["GateResult", "GateRunner", "ResourceGuard", "ResourceReport"]


def __getattr__(name: str) -> Any:
    if name in {"GateResult", "GateRunner"}:
        from ..gates import GateResult, GateRunner

        return {"GateResult": GateResult, "GateRunner": GateRunner}[name]
    raise AttributeError(name)
