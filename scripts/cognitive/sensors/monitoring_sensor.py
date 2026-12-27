#!/usr/bin/env python3
"""
Monitoring Sensor for Cognitive Brain Integration

Exposes artifact monitoring system state to the Cognitive Brain
for autonomous decision-making and self-healing capabilities.

Author: GitHub Copilot (AI Agent)
Created: 2026-01-22
Version: 1.0.0
"""

import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
_SUCCESS_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
_FAILURE_CONCLUSIONS = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
)
_TERMINAL_CONCLUSIONS = _SUCCESS_CONCLUSIONS | _FAILURE_CONCLUSIONS


class MonitoringStateUnavailable(RuntimeError):
    """Monitoring state is absent, incomplete, or malformed."""


class MonitoringSensor:
    """Cognitive Brain sensor for artifact monitoring system."""

    def __init__(self, state_file: Optional[Path] = None, config_file: Optional[Path] = None):
        self.state_file = state_file or Path(".codex/monitoring/state/monitor_state.json")
        self.config_file = config_file or Path(".codex/config/monitoring.yaml")
        self._thresholds = self._default_thresholds()
        self._workflow_overrides: dict[str, dict[str, float]] = {}
        self._config_mtime: Optional[float] = None
        self._load_threshold_config(force=True)

    def _default_thresholds(self) -> dict[str, float]:
        return {
            "severity_threshold": 0.8,
            "consecutive_threshold": 3.0,
            "confidence_threshold": 0.8,
        }

    def _safe_float(
        self,
        value: Any,
        fallback: float,
        *,
        minimum: float | None = None,
        maximum: float | None = None,
        integer: bool = False,
    ) -> float:
        if isinstance(value, bool):
            return fallback
        try:
            parsed = float(value)
        except (OverflowError, TypeError, ValueError):
            return fallback
        if (
            not math.isfinite(parsed)
            or (minimum is not None and parsed < minimum)
            or (maximum is not None and parsed > maximum)
            or (integer and not parsed.is_integer())
        ):
            return fallback
        return parsed

    def _load_threshold_config(self, force: bool = False):
        defaults = self._default_thresholds()
        attempted_mtime: float | None = None

        if yaml is None:
            self._thresholds = defaults
            self._workflow_overrides = {}
            return

        if not self.config_file.exists():
            self._thresholds = defaults
            self._workflow_overrides = {}
            self._config_mtime = None
            return

        try:
            attempted_mtime = self.config_file.stat().st_mtime
            if (
                not force
                and self._config_mtime is not None
                and attempted_mtime == self._config_mtime
            ):
                return

            payload = yaml.safe_load(self.config_file.read_text()) or {}
            cb = payload.get("cognitive_brain", {}) if isinstance(payload, dict) else {}
            thresholds = cb.get("thresholds", {}) if isinstance(cb, dict) else {}

            self._thresholds = {
                "severity_threshold": self._safe_float(
                    thresholds.get("severity_threshold"),
                    defaults["severity_threshold"],
                    minimum=0.0,
                    maximum=1.0,
                ),
                "consecutive_threshold": self._safe_float(
                    thresholds.get("consecutive_threshold"),
                    defaults["consecutive_threshold"],
                    minimum=1.0,
                    integer=True,
                ),
                "confidence_threshold": self._safe_float(
                    thresholds.get("confidence_threshold"),
                    defaults["confidence_threshold"],
                    minimum=0.0,
                    maximum=1.0,
                ),
            }
            overrides = thresholds.get("per_workflow_overrides", {})
            self._workflow_overrides = overrides if isinstance(overrides, dict) else {}
            self._config_mtime = attempted_mtime
        except Exception as e:
            logger.warning(f"Failed loading threshold config {self.config_file}: {e}")
            self._thresholds = defaults
            self._workflow_overrides = {}
            if attempted_mtime is not None:
                # Record the failed-attempt mtime so we do not repeatedly reload
                # and re-warn until the file changes again.
                self._config_mtime = attempted_mtime

    def _maybe_reload_config(self):
        config_file = getattr(self, "config_file", None)
        if config_file is None:
            return
        if not config_file.exists():
            if getattr(self, "_config_mtime", None) is not None:
                self._load_threshold_config(force=True)
            return

        try:
            current = config_file.stat().st_mtime
            if self._config_mtime is None or current != self._config_mtime:
                self._load_threshold_config(force=True)
        except Exception as e:
            logger.warning(f"Failed checking threshold config mtime: {e}")

    def _thresholds_for_workflow(self, workflow: str | None) -> dict[str, float]:
        thresholds = dict(self._thresholds)
        if workflow and workflow in self._workflow_overrides:
            override = self._workflow_overrides.get(workflow, {})
            if isinstance(override, dict):
                thresholds["severity_threshold"] = self._safe_float(
                    override.get("severity_threshold"),
                    thresholds["severity_threshold"],
                    minimum=0.0,
                    maximum=1.0,
                )
                thresholds["consecutive_threshold"] = self._safe_float(
                    override.get("consecutive_threshold"),
                    thresholds["consecutive_threshold"],
                    minimum=1.0,
                    integer=True,
                )
                thresholds["confidence_threshold"] = self._safe_float(
                    override.get("confidence_threshold"),
                    thresholds["confidence_threshold"],
                    minimum=0.0,
                    maximum=1.0,
                )
        return thresholds

    def get_system_health(self) -> dict[str, Any]:
        """Get overall monitoring system health status."""
        try:
            state = self._load_state()
            workflows = state.get("workflows", {})
            total = len(workflows)
            failing = sum(
                1 for w in workflows.values() if w.get("last_status") in _FAILURE_CONCLUSIONS
            )
            health_score = (total - failing) / total * 100

            return {
                "status": (
                    "healthy"
                    if health_score >= 80
                    else "degraded" if health_score >= 50 else "critical"
                ),
                "health_score": health_score,
                "total_workflows": total,
                "failing_workflows": failing,
                "last_check": state.get("last_run"),
                "metrics": state.get("metrics", {}),
            }
        except Exception as e:
            logger.error(f"Error getting system health: {e}")
            return {"status": "unknown", "error": str(e)}

    def get_active_failures(self) -> list[dict[str, Any]]:
        """Get list of currently active workflow failures."""
        try:
            state = self._load_state()
            workflows = state.get("workflows", {})
            active_failures = []

            for name, data in workflows.items():
                if (
                    data.get("last_status") in _FAILURE_CONCLUSIONS
                    and data.get("consecutive_failures", 0) >= 2
                ):
                    active_failures.append(
                        {
                            "workflow": name,
                            "consecutive_failures": data.get("consecutive_failures", 0),
                            "failure_rate": self._normalized_failure_rate(data),
                            "failure_rate_unit": "fraction",
                            "last_failure": data.get("last_failure"),
                            "open_issue": data.get("open_issue_number"),
                            "severity": self._calculate_severity(data),
                        }
                    )

            active_failures.sort(key=lambda x: x["severity"], reverse=True)
            return active_failures
        except Exception as e:
            logger.error(f"Error getting active failures: {e}")
            return []

    def should_propose_action(self) -> tuple[bool, str, float]:
        """Determine if Cognitive Brain should propose an autonomous action."""
        try:
            self._maybe_reload_config()
            health = self.get_system_health()
            failures = self.get_active_failures()

            health_status = health.get("status")
            raw_health_score = health.get("health_score")
            if (
                health_status not in {"healthy", "degraded", "critical"}
                or isinstance(raw_health_score, bool)
                or not isinstance(raw_health_score, (int, float))
            ):
                return False, "Monitoring evidence unavailable", 0.0
            health_score = float(raw_health_score)
            critical_failures = 0
            for failure in failures:
                thresholds = self._thresholds_for_workflow(failure.get("workflow"))
                severity_threshold = thresholds["severity_threshold"]
                consecutive_threshold = int(thresholds["consecutive_threshold"])
                if (
                    failure.get("severity", 0) >= severity_threshold
                    and failure.get("consecutive_failures", 0) >= consecutive_threshold
                ):
                    critical_failures += 1

            if health_score < 50 and critical_failures >= 3:
                return True, "Critical system health with multiple severe failures", 0.9
            if health_score < 80 and critical_failures >= 2:
                return True, "Degraded health with critical failures", 0.75
            if health_score < 80:
                return False, "System degraded but not critical", 0.5
            return False, "System healthy, no action needed", 0.3
        except Exception as e:
            logger.error(f"Error in action decision: {e}")
            return False, f"Error: {e}", 0.0

    def export_state_for_cognitive_brain(self) -> dict[str, Any]:
        """Export complete monitoring state for Cognitive Brain."""
        return {
            "sensor_type": "artifact_monitoring",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "system_health": self.get_system_health(),
            "active_failures": self.get_active_failures(),
            "action_recommendation": self.should_propose_action(),
        }

    def _load_state(self) -> dict[str, Any]:
        """Load complete monitoring state, failing closed on absence or invalidity."""
        if not self.state_file.exists():
            raise MonitoringStateUnavailable("monitoring state file is unavailable")
        try:
            with open(self.state_file, encoding="utf-8") as stream:
                state = json.load(stream)
        except Exception as exc:
            raise MonitoringStateUnavailable("monitoring state is unreadable") from exc
        if not isinstance(state, dict):
            raise MonitoringStateUnavailable("monitoring state must be an object")
        workflows = state.get("workflows")
        if not isinstance(workflows, dict) or not workflows:
            raise MonitoringStateUnavailable("monitoring state has no workflows")
        if not isinstance(state.get("last_run"), str) or not state["last_run"]:
            raise MonitoringStateUnavailable("monitoring state lacks a last-run marker")
        for workflow in workflows.values():
            if (
                not isinstance(workflow, dict)
                or workflow.get("last_status") not in _TERMINAL_CONCLUSIONS
            ):
                raise MonitoringStateUnavailable("monitoring workflow status is incomplete")
        return state

    def _normalized_failure_rate(self, workflow_data: dict[str, Any]) -> float:
        """Return a canonical 0–1 failure rate from persisted monitor state."""
        raw_failure_rate = workflow_data.get("failure_rate", 0)
        if isinstance(raw_failure_rate, bool):
            raise ValueError("failure rate must be numeric")
        try:
            failure_rate = float(raw_failure_rate)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError("failure rate must be numeric") from exc
        rate_unit = workflow_data.get("failure_rate_unit")
        if rate_unit == "percent":
            if not math.isfinite(failure_rate) or not 0.0 <= failure_rate <= 100.0:
                raise ValueError("percentage failure rate must be between zero and one hundred")
            normalized_rate = failure_rate / 100.0
        elif rate_unit == "fraction":
            if not math.isfinite(failure_rate) or not 0.0 <= failure_rate <= 1.0:
                raise ValueError("fraction failure rate must be between zero and one")
            normalized_rate = failure_rate
        elif rate_unit is None:
            if not math.isfinite(failure_rate) or not 0.0 <= failure_rate <= 100.0:
                raise ValueError("failure rate must be between zero and one hundred")
            normalized_rate = failure_rate / 100.0 if failure_rate > 1.0 else failure_rate
        else:
            raise ValueError("failure rate unit is invalid")
        return normalized_rate

    def _calculate_severity(self, workflow_data: dict[str, Any]) -> float:
        """Calculate failure severity (0.0-1.0)."""
        consecutive = workflow_data.get("consecutive_failures", 0)
        normalized_rate = self._normalized_failure_rate(workflow_data)
        return min((consecutive / 10 * 0.6) + (normalized_rate * 0.4), 1.0)


def main():
    """CLI interface for monitoring sensor."""
    import argparse

    parser = argparse.ArgumentParser(description="Monitoring Sensor for Cognitive Brain")
    parser.add_argument("--health", action="store_true", help="Get system health")
    parser.add_argument("--failures", action="store_true", help="Get active failures")
    parser.add_argument("--export", action="store_true", help="Export full state")
    args = parser.parse_args()

    sensor = MonitoringSensor()

    if args.health:
        print(json.dumps(sensor.get_system_health(), indent=2))
    elif args.failures:
        print(json.dumps(sensor.get_active_failures(), indent=2))
    elif args.export:
        print(json.dumps(sensor.export_state_for_cognitive_brain(), indent=2))
    else:
        health = sensor.get_system_health()
        should_act, reason, confidence = sensor.should_propose_action()
        score = health.get("health_score")
        score_text = f"{score:.1f}%" if type(score) in (int, float) else "unavailable"
        print(f"System Health: {health['status']} ({score_text})")
        print(f"Action Needed: {should_act}")
        if should_act:
            print(f"Reason: {reason} (Confidence: {confidence:.2f})")


if __name__ == "__main__":
    main()
