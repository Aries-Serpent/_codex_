#!/usr/bin/env python3
"""
Self-Healing Validation Loop for Monitoring System

Validates autonomous actions and adjusts confidence thresholds based on outcomes.

Author: GitHub Copilot (AI Agent)
Created: 2026-01-22
Version: 1.0.0
"""

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class HistoryPersistenceError(RuntimeError):
    """Healing trend history could not be loaded or persisted safely."""


class SelfHealingValidator:
    """Validates autonomous actions and learns from outcomes."""

    def __init__(self, history_file: Optional[Path] = None):
        self.history_file = history_file or Path(
            ".codex/monitoring/state/self_healing_history.json"
        )
        self.history_file.parent.mkdir(parents=True, exist_ok=True)

    def validate_action_outcome(
        self, action: dict[str, Any], outcome: dict[str, Any]
    ) -> dict[str, Any]:
        """
        Validate outcome of an autonomous action.

        Args:
            action: The action that was executed
            outcome: The result of the action

        Returns:
            Validation result with confidence adjustment
        """
        workflow = action.get("workflow")
        action_type = action.get("action_type")
        initial_confidence = action.get("confidence", 0)

        receipt = outcome.get("receipt")
        receipt_verified = (
            isinstance(receipt, dict)
            and receipt.get("authorized") is True
            and isinstance(receipt.get("receipt_id"), str)
            and bool(receipt["receipt_id"])
            and receipt.get("action_type") == action_type
            and receipt.get("workflow") == workflow
            and receipt.get("status") in {"success", "completed", "succeeded", "failure", "failed"}
        )
        receipt_succeeded = isinstance(receipt, dict) and receipt.get("status") in {
            "success",
            "completed",
            "succeeded",
        }
        execution_succeeded = outcome.get("status") in {
            "executed",
            "success",
            "completed",
            "succeeded",
        }
        success = receipt_verified and receipt_succeeded and execution_succeeded

        if not receipt_verified:
            confidence_delta = 0.0
            validation_status = "unavailable"
        elif success:
            confidence_delta = +0.05
            validation_status = "validated"
        else:
            confidence_delta = -0.1
            validation_status = "failed"

        new_confidence = max(0.0, min(1.0, initial_confidence + confidence_delta))

        result = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "workflow": workflow,
            "action_type": action_type,
            "validation_status": validation_status,
            "initial_confidence": initial_confidence,
            "confidence_adjustment": confidence_delta,
            "new_confidence": new_confidence,
            "success": success,
            "receipt_verified": receipt_verified,
            "receipt_id": receipt.get("receipt_id") if isinstance(receipt, dict) else None,
        }

        # Save to history
        self._save_to_history(result)

        return result

    def get_confidence_for_action(self, action_type: str, workflow: str) -> float:
        """Get adjusted confidence for action type based on history."""
        history = self._load_history()

        # Filter relevant actions
        relevant = [
            h
            for h in history
            if h.get("action_type") == action_type and h.get("workflow") == workflow
        ]

        if not relevant:
            return 0.7  # Default confidence

        # Calculate average confidence from recent outcomes
        recent = relevant[-10:]  # Last 10 actions
        return sum(h.get("new_confidence", 0.7) for h in recent) / len(recent)

    def get_trend(self, action_type: str, workflow: str) -> dict[str, Any]:
        """Return a persisted own-marker trend for one action/workflow pair."""
        records = [
            item
            for item in self._load_history()
            if item.get("action_type") == action_type and item.get("workflow") == workflow
        ]
        if not records:
            return {
                "available": False,
                "sample_count": 0,
                "verified_count": 0,
                "success_rate": None,
                "average_confidence": None,
            }
        verified = [item for item in records if item.get("receipt_verified") is True]
        return {
            "available": bool(verified),
            "sample_count": len(records),
            "verified_count": len(verified),
            "success_rate": (
                sum(1 for item in verified if item.get("success") is True) / len(verified)
                if verified
                else None
            ),
            "average_confidence": (
                sum(float(item.get("new_confidence", 0.0)) for item in verified) / len(verified)
                if verified
                else None
            ),
        }

    def _load_history(self) -> list[dict[str, Any]]:
        """Load durable healing history, propagating corrupt persistence."""
        if not self.history_file.exists():
            return []
        try:
            with open(self.history_file, encoding="utf-8") as stream:
                history = json.load(stream)
        except Exception as exc:
            raise HistoryPersistenceError("self-healing history is unreadable") from exc
        if not isinstance(history, list) or any(not isinstance(item, dict) for item in history):
            raise HistoryPersistenceError("self-healing history must be an object list")
        return history

    def _save_to_history(self, result: dict[str, Any]) -> None:
        """Atomically persist durable validation history or fail closed."""
        history = self._load_history()
        history.append(result)
        if len(history) > 1000:
            history = history[-1000:]
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.history_file.parent,
                prefix=f".{self.history_file.name}.",
                delete=False,
            ) as stream:
                temporary_path = Path(stream.name)
                json.dump(history, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self.history_file)
        except Exception as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise HistoryPersistenceError("self-healing history write failed") from exc


def main():
    """CLI interface for self-healing validator."""
    import argparse

    parser = argparse.ArgumentParser(description="Self-Healing Validation Loop")
    parser.add_argument("--history", action="store_true", help="Show validation history")
    parser.add_argument("--stats", action="store_true", help="Show validation statistics")
    args = parser.parse_args()

    validator = SelfHealingValidator()

    if args.history:
        history = validator._load_history()
        print(json.dumps(history[-20:], indent=2))  # Last 20 entries
    elif args.stats:
        history = validator._load_history()
        total = len(history)
        successful = len([h for h in history if h.get("success")])
        success_rate = successful / total * 100 if total else 0.0
        failure_rate = (total - successful) / total * 100 if total else 0.0
        print(f"Total Validations: {total}")
        print(f"Successful: {successful} ({success_rate:.1f}%)")
        print(f"Failed: {total-successful} ({failure_rate:.1f}%)")
    else:
        print("Self-Healing Validator ready")
        print("Use --history to view history or --stats for statistics")


if __name__ == "__main__":
    main()
