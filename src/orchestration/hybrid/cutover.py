"""Durable, fail-closed quantum-hybrid shadow/canary cutover state."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import IntEnum
from pathlib import Path
from typing import Any, Callable, Mapping

from .shadow_mode import ShadowComparison, ShadowExecutor, SolverResult


class CutoverBlocked(RuntimeError):
    """Raised when stage promotion evidence or state transition is invalid."""


class CutoverStage(IntEnum):
    SHADOW = 0
    ONE = 1
    FIVE = 5
    TWENTY_FIVE = 25
    FULL = 100


@dataclass(frozen=True, slots=True)
class HybridCutoverState:
    stage: CutoverStage
    shadow_enabled: bool
    feature_enabled: bool
    classical_fallback: bool
    evidence_digest: str
    updated_at: str

    def to_dict(self) -> dict[str, object]:
        return {
            "stage": int(self.stage),
            "shadow_enabled": self.shadow_enabled,
            "feature_enabled": self.feature_enabled,
            "classical_fallback": self.classical_fallback,
            "evidence_digest": self.evidence_digest,
            "updated_at": self.updated_at,
        }


class DurableHybridCutover:
    """Persist and reconcile shadow/canary stage state with feature flags."""

    _PROGRESSION = {
        CutoverStage.SHADOW: CutoverStage.ONE,
        CutoverStage.ONE: CutoverStage.FIVE,
        CutoverStage.FIVE: CutoverStage.TWENTY_FIVE,
        CutoverStage.TWENTY_FIVE: CutoverStage.FULL,
    }

    def __init__(
        self,
        state_path: str | Path,
        *,
        feature_flag_sync: Callable[[CutoverStage, bool], None] | None = None,
        fallback: Callable[[], bool] | None = None,
    ) -> None:
        self.state_path = Path(state_path)
        self.feature_flag_sync = feature_flag_sync
        self.fallback = fallback
        self._state = self._load_or_default()

    @staticmethod
    def _utcnow() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _load_or_default(self) -> HybridCutoverState:
        if not self.state_path.exists():
            return HybridCutoverState(
                stage=CutoverStage.SHADOW,
                shadow_enabled=True,
                feature_enabled=False,
                classical_fallback=True,
                evidence_digest="0" * 64,
                updated_at=self._utcnow(),
            )
        if self.state_path.is_symlink() or not self.state_path.is_file():
            raise CutoverBlocked("cutover state path is unsafe")
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CutoverBlocked("cutover state is unreadable") from exc
        if not isinstance(payload, dict):
            raise CutoverBlocked("cutover state must be a mapping")
        try:
            stage = CutoverStage(int(payload["stage"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise CutoverBlocked("cutover stage is invalid") from exc
        booleans = (
            payload.get("shadow_enabled"),
            payload.get("feature_enabled"),
            payload.get("classical_fallback"),
        )
        if any(type(value) is not bool for value in booleans):
            raise CutoverBlocked("cutover state booleans are invalid")
        digest = str(payload.get("evidence_digest") or "")
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise CutoverBlocked("cutover evidence digest is invalid")
        updated_at = str(payload.get("updated_at") or "")
        try:
            datetime.strptime(updated_at, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise CutoverBlocked("cutover timestamp is invalid") from exc
        state = HybridCutoverState(
            stage=stage,
            shadow_enabled=bool(payload["shadow_enabled"]),
            feature_enabled=bool(payload["feature_enabled"]),
            classical_fallback=bool(payload["classical_fallback"]),
            evidence_digest=digest,
            updated_at=updated_at,
        )
        if stage is CutoverStage.SHADOW:
            if state.feature_enabled:
                raise CutoverBlocked("shadow stage cannot enable the feature")
        elif not state.feature_enabled:
            raise CutoverBlocked("canary stage requires feature enablement")
        if not state.classical_fallback:
            raise CutoverBlocked("classical fallback must remain enabled")
        return state

    def _save(self, state: HybridCutoverState) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_name(self.state_path.name + ".tmp")
        temporary.write_text(
            json.dumps(state.to_dict(), sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(self.state_path)

    @staticmethod
    def _evidence_digest(evidence: Mapping[str, Any]) -> str:
        canonical = json.dumps(
            dict(evidence), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get_state(self) -> HybridCutoverState:
        return self._state

    def promote(
        self, target_stage: CutoverStage | int, evidence: Mapping[str, Any]
    ) -> HybridCutoverState:
        if isinstance(target_stage, bool):
            raise CutoverBlocked("target cutover stage is invalid")
        try:
            target = CutoverStage(int(target_stage))
        except (TypeError, ValueError) as exc:
            raise CutoverBlocked("target cutover stage is invalid") from exc
        expected = self._PROGRESSION.get(self._state.stage)
        if expected is None:
            raise CutoverBlocked("full rollout is terminal and cannot be promoted further")
        if target is not expected:
            raise CutoverBlocked("cutover stages must advance 0→1→5→25→100 without skips")
        if not isinstance(evidence, Mapping):
            raise CutoverBlocked("cutover evidence is unavailable")
        if evidence.get("external_verifier_passed") is not True:
            raise CutoverBlocked("external verifier evidence is missing")
        if evidence.get("g5_passed") is not True:
            raise CutoverBlocked("G5 evidence is missing")
        if evidence.get("policy_passed") is not True:
            raise CutoverBlocked("policy evidence is missing")

        state = HybridCutoverState(
            stage=target,
            shadow_enabled=target is CutoverStage.SHADOW,
            feature_enabled=target is not CutoverStage.SHADOW,
            classical_fallback=True,
            evidence_digest=self._evidence_digest(evidence),
            updated_at=self._utcnow(),
        )
        try:
            self._save(state)
            if self.feature_flag_sync is not None:
                self.feature_flag_sync(target, state.feature_enabled)
        except Exception as exc:
            if isinstance(exc, CutoverBlocked):
                raise
            self._save(
                HybridCutoverState(
                    stage=CutoverStage.SHADOW,
                    shadow_enabled=True,
                    feature_enabled=False,
                    classical_fallback=True,
                    evidence_digest="0" * 64,
                    updated_at=self._utcnow(),
                )
            )
            raise CutoverBlocked("feature flag sync failed; cutover demoted to shadow") from exc
        self._state = state
        return state

    def demote(self, reason: str = "manual rollback") -> HybridCutoverState:
        state = HybridCutoverState(
            stage=CutoverStage.SHADOW,
            shadow_enabled=True,
            feature_enabled=False,
            classical_fallback=True,
            evidence_digest=hashlib.sha256(reason.encode("utf-8")).hexdigest(),
            updated_at=self._utcnow(),
        )
        self._save(state)
        if self.feature_flag_sync is not None:
            self.feature_flag_sync(CutoverStage.SHADOW, False)
        self._state = state
        return state

    def record_sla_breach(self, reason: str = "SLA breach") -> HybridCutoverState:
        if self.fallback is not None:
            try:
                self.fallback()
            except Exception as exc:
                reason = f"{reason}; fallback_failed={type(exc).__name__}"
        return self.demote(reason)

    def execute_shadow(
        self,
        decision_id: str,
        classical_solver: Callable[..., SolverResult],
        hybrid_solver: Callable[..., SolverResult],
        solver_params: Mapping[str, Any],
        seed: int | None = None,
        timeout_ms: float = 5000.0,
    ) -> ShadowComparison:
        if self._state.stage is not CutoverStage.SHADOW:
            raise CutoverBlocked("durable shadow execution requires shadow stage")
        executor = ShadowExecutor(timeout_ms=timeout_ms)
        return executor.execute_parallel(
            decision_id,
            classical_solver,
            hybrid_solver,
            dict(solver_params),
            seed,
        )


__all__ = [
    "CutoverBlocked",
    "CutoverStage",
    "DurableHybridCutover",
    "HybridCutoverState",
]
