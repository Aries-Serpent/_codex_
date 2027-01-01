"""Focused tests for autonomy task leases and gate-verified learning."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from codex.autonomy.engine import AutonomyEngine
from codex.autonomy.state_db import UnifiedStateDB


def test_engine_acquires_and_releases_owned_task_lease(tmp_path: Path) -> None:
    engine = AutonomyEngine(tmp_path, profile="github-codespace-4c", task_id="engine-lease")
    assert engine.acquire(base_sha="a" * 40) is True

    engine.release(state="failed")
    engine.close()

    with UnifiedStateDB(tmp_path) as database:
        row = database.connection.execute(
            "SELECT state, lease_owner, lease_until FROM tasks WHERE id = ?",
            ("engine-lease",),
        ).fetchone()
    assert row["state"] == "failed"
    assert row["lease_owner"] is None
    assert row["lease_until"] is None


def test_state_db_rejects_unverified_learning_episode(tmp_path: Path) -> None:
    with UnifiedStateDB(tmp_path) as database:
        try:
            database.record_episode(
                episode_id="unverified",
                task_id="task",
                traceback_signature="none",
                diff_hash="f" * 64,
                outcome="unverified",
                gate_verified=False,
                success=True,
            )
        except ValueError as exc:
            assert "gate-verified" in str(exc)
        else:
            raise AssertionError("unverified episode was accepted")


def test_engine_records_only_evidence_backed_gate_episode(tmp_path: Path) -> None:
    engine = AutonomyEngine(tmp_path, task_id="engine-learning")
    engine.acquire()
    unverified = SimpleNamespace(
        gate="G0",
        passed=False,
        detail="blocked",
        evidence_path=None,
        changed_files=(),
    )

    assert engine.record_verification_episode([unverified]) is False
    verified = [
        SimpleNamespace(
            gate=f"G{index}",
            passed=True,
            detail="passed",
            evidence_path=tmp_path / f"G{index}.json",
            changed_files=("src/example.py",),
        )
        for index in range(6)
    ]
    assert engine.record_verification_episode(verified) is True
    engine.release(state="verified")
    engine.close()

    with UnifiedStateDB(tmp_path) as database:
        episode = database.connection.execute(
            "SELECT gate_verified, success FROM episodes WHERE task_id = ?",
            ("engine-learning",),
        ).fetchone()
        patterns = database.connection.execute("SELECT COUNT(*) FROM patterns").fetchone()[0]
    assert episode["gate_verified"] == 1
    assert episode["success"] == 1
    assert patterns == 1
