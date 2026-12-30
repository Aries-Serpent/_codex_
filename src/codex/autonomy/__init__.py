"""Dual-mode autonomous execution core for Codespaces and offline workstations."""

import sys
from importlib import import_module
from pathlib import Path

from .control_plane import (
    CircuitBreaker,
    CycleOutcome,
    GovernanceControlPlane,
    GovernanceDenied,
    TaskLimits,
)
from .provider import (
    TOKEN_BUDGETS,
    BudgetSlot,
    GenerationProvider,
    GenerationRequest,
    GenerationResponse,
    ProfileProvider,
    TokenBudget,
)
from .state_db import UnifiedStateDB
from .worktree import WorktreeManager

_legacy_autonomy_path = Path(__file__).resolve().parents[2] / "aries_serpent_core" / "autonomy"
if _legacy_autonomy_path.is_dir() and str(_legacy_autonomy_path) not in __path__:
    __path__.append(str(_legacy_autonomy_path))

_legacy_module_names = (
    "audit",
    "expansion_gate",
    "ingress",
    "prompt_registry",
    "registry",
    "token_broker",
)
for _module_name in _legacy_module_names:
    _canonical_module = import_module(f"aries_serpent_core.autonomy.{_module_name}")
    sys.modules[f"{__name__}.{_module_name}"] = _canonical_module
    globals()[_module_name] = _canonical_module
_legacy_package = import_module("aries_serpent_core.autonomy")
for _export_name in _legacy_package.__all__:
    globals()[_export_name] = getattr(_legacy_package, _export_name)

__all__ = [
    "BudgetSlot",
    "CircuitBreaker",
    "CycleOutcome",
    "GenerationProvider",
    "GenerationRequest",
    "GenerationResponse",
    "GovernanceControlPlane",
    "GovernanceDenied",
    "ProfileProvider",
    "TaskLimits",
    "TokenBudget",
    "TOKEN_BUDGETS",
    "UnifiedStateDB",
    "WorktreeManager",
    *_legacy_package.__all__,
]
