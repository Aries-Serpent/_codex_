"""
Test Post Check Validation

Test module for post check validation.
"""

from __future__ import annotations

from pathlib import Path

from tools import post_check_validation


def test_fast_validation_preserves_tracked_junit_artifact() -> None:
    script = (Path(__file__).resolve().parents[2] / "scripts" / "run_validation.sh").read_text(encoding="utf-8")
    assert 'git -C "$ROOT" ls-files --error-unmatch validation-junit.xml' in script
    assert 'else\n  rm -f "$JUNIT_XML"' in script


def test_post_check_validation_passes(monkeypatch) -> None:
    # Ensure environment keys that affect MLflow guards do not leak between tests.
    for key in ("MLFLOW_TRACKING_URI", "CODEX_MLFLOW_URI", "MLFLOW_ALLOW_REMOTE"):
        monkeypatch.delenv(key, raising=False)

    report = post_check_validation.run_post_check_validation()
    assert report.passed, report.to_dict()
    for check in report.checks:
        assert check.passed, f"{check.name} failed: {check.details}"
