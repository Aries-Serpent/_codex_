"""Focused tests for the fail-closed autonomy control plane."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from codex.autonomy.control_plane import (
    CircuitBreaker,
    CycleOutcome,
    GovernanceControlPlane,
    GovernanceDenied,
)


def test_governance_blocks_governance_git_and_secret_mutations(tmp_path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    plane = GovernanceControlPlane(tmp_path)

    for relative in ("governance/policy.py", ".git/config", ".env", "keys/private.pem"):
        with pytest.raises(GovernanceDenied):
            plane.validate_mutation(relative, worktree=worktree)


def test_patch_attempt_limit_is_three(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    diffs = [f"--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+value-{index}\n" for index in range(4)]

    for diff in diffs[:3]:
        plane.record_patch_attempt(diff)
    plane.record_patch_attempt(diffs[0])
    with pytest.raises(GovernanceDenied):
        plane.record_patch_attempt(diffs[3])


def test_change_caps_and_diff_hash(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    lines = "\n".join(f"+line-{index}" for index in range(1001))
    diff = "--- a/huge.txt\n+++ b/huge.txt\n@@ -0,0 +1,1001 @@\n" + lines
    with pytest.raises(GovernanceDenied):
        plane.record_patch_attempt(diff)

    files = "\n".join(f"+++ b/file-{index}.txt" for index in range(21))
    with pytest.raises(GovernanceDenied):
        plane.validate_diff(files)


def test_model_and_executor_circuits_open_at_exact_thresholds() -> None:
    model = CircuitBreaker("model", failure_threshold=3, recovery_seconds=600)
    executor = CircuitBreaker("executor", failure_threshold=5, recovery_seconds=300)

    for _ in range(2):
        model.record_failure()
    assert model.state == "closed"
    model.record_failure()
    assert model.state == "open"
    assert not model.can_call()

    for _ in range(4):
        executor.record_failure()
    assert executor.state == "closed"
    executor.record_failure()
    assert executor.state == "open"


def test_half_open_allows_only_one_probe(monkeypatch) -> None:
    now = [100.0]
    circuit = CircuitBreaker("model", failure_threshold=1, recovery_seconds=10)
    circuit._clock = lambda: now[0]
    circuit.record_failure()
    now[0] = 111.0

    assert circuit.can_call()
    assert circuit.state == "half_open"
    assert not circuit.can_call()
    circuit.record_success()
    assert circuit.state == "closed"


def test_improvement_requires_strict_reduction_or_gate_advance(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    previous = CycleOutcome(failing_assertions=5, highest_passing_gate=2)

    assert plane.record_cycle(
        previous,
        CycleOutcome(failing_assertions=4, highest_passing_gate=2),
    )
    assert plane.record_cycle(
        CycleOutcome(failing_assertions=4, highest_passing_gate=2),
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
    )
    assert plane.consecutive_no_improvement == 0

    assert not plane.record_cycle(
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
    )
    assert not plane.record_cycle(
        CycleOutcome(failing_assertions=4, highest_passing_gate=3),
        CycleOutcome(failing_assertions=5, highest_passing_gate=3),
    )
    assert plane.consecutive_no_improvement == 2
    with pytest.raises(GovernanceDenied):
        plane.assert_task_within_bounds()


def test_oscillation_guard_triggers_on_second_exact_pair(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    assert not plane.record_oscillation("TypeError: bad", "a" * 64)
    assert plane.record_oscillation("TypeError: bad", "a" * 64)


def test_bash_allowlist_rejects_shell_invocation(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    with pytest.raises(GovernanceDenied):
        plane.validate_subprocess(("bash", "-c", "echo touch"))
    with pytest.raises(GovernanceDenied):
        plane.validate_subprocess(("/tmp/git", "status"))


def test_python_allowlist_rejects_inline_and_external_code(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    with pytest.raises(GovernanceDenied, match="inline"):
        plane.validate_subprocess(("python", "-c", "print('unsafe')"))
    with pytest.raises(GovernanceDenied, match="script"):
        plane.validate_subprocess(("python", "/tmp/external.py"))
    with pytest.raises(GovernanceDenied, match="script"):
        plane.validate_subprocess(("python", "/tmp/external.txt"))


def test_duplicate_patch_hash_is_not_counted_twice(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    diff = "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n"
    plane.record_patch_attempt(diff)
    plane.record_patch_attempt(diff)
    assert plane.patch_attempts == 1


def test_healing_command_validates_against_supplied_worktree(tmp_path) -> None:
    from scripts.cognitive.healing_loop import run_cmd

    script = tmp_path / "scripts" / "ci" / "probe.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')\n", encoding="utf-8")

    code, output = run_cmd(["python", str(script)], cwd=tmp_path)

    assert code == 0
    assert "ok" in output.splitlines()


def test_task_id_cannot_escape_runtime_directories(tmp_path) -> None:
    with pytest.raises(GovernanceDenied, match="task ID"):
        GovernanceControlPlane(tmp_path, task_id="../outside")
    with pytest.raises(GovernanceDenied, match="task ID"):
        GovernanceControlPlane(tmp_path, task_id="x" * 129)


def test_explicit_safe_mode_disable_is_fail_closed(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        '[governance]\nsafe_mode = "false"\n',
        encoding="utf-8",
    )
    plane = GovernanceControlPlane(tmp_path)
    assert plane.safe_mode is False
    with pytest.raises(GovernanceDenied, match="SAFE_MODE"):
        plane.assert_task_within_bounds()


def test_legacy_autonomy_namespace_resolves_to_canonical_modules() -> None:
    from aries_serpent_core.autonomy import registry as canonical_registry
    from codex.autonomy import registry as compatibility_registry

    assert (
        Path(compatibility_registry.__file__).resolve()
        == Path(canonical_registry.__file__).resolve()
    )
    assert compatibility_registry is canonical_registry
    assert compatibility_registry.AutonomyRegistry is canonical_registry.AutonomyRegistry
