"""Focused tests for the fail-closed autonomy control plane."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from codex.autonomy.control_plane import (
    AuthorizationSnapshot,
    CircuitBreaker,
    CycleOutcome,
    EvidenceState,
    ExactShaBinding,
    GovernanceControlPlane,
    GovernanceDenied,
    scrub_subprocess_environment,
)


TEST_HEAD_SHA = "e1c4a5056885e37472b2911c59ba5ef192a41a77"  # pragma: allowlist secret
TEST_BASE_SHA = "8f32d456f7385701bc0b16c58ef9e4637b8d2623"  # pragma: allowlist secret


def test_authorization_snapshot_publication_permissions_fail_closed(tmp_path) -> None:
    snapshot = AuthorizationSnapshot(
        repository="Aries-Serpent/_codex_",
        branch="copilot/session-codespace-baseline-measurement",
        head_sha=TEST_HEAD_SHA,
        base_sha=TEST_BASE_SHA,
        base_branch="0D_base_",
        observed_at="2027-01-01T06:42:42Z",
        selected_actor="mbaetiong",
        selected_source="CODEX_MASTER_KEY",
        credential_state=EvidenceState.PASS,
        live_transport=EvidenceState.PASS,
        operation_permissions={"branch.push": EvidenceState.UNKNOWN},
        dirty_paths=("docs/agent/CODESPACE_4C16G32G_BASELINE.md",),
        untracked_paths=("tests/autonomous/test_codespace_4c16g32g_baseline.py",),
    )

    permission = snapshot.publication_permission("branch.push")

    assert permission.state is EvidenceState.UNKNOWN
    assert permission.reason == "live task-scoped operation evidence is UNKNOWN"
    assert permission.evidence_sha256 == snapshot.digest()
    assert snapshot.exact_head_matches(snapshot.head_sha)
    assert not snapshot.exact_head_matches("a" * 40)


def test_exact_sha_binding_requires_all_delivery_heads_to_match() -> None:
    head = TEST_HEAD_SHA
    base = TEST_BASE_SHA
    binding = ExactShaBinding(
        repository="Aries-Serpent/_codex_",
        base_branch="0D_base_",
        base_sha=base,
        head_sha=head,
        worktree_sha=head,
        candidate_sha=head,
        diff_hash="a" * 64,
        pr_number=5801,
        issue_number=5801,
        review_sha=head,
        check_sha=head,
        closeout_sha=head,
    )

    assert binding.reconcile(
        current_base_sha=base,
        current_head_sha=head,
        current_worktree_sha=head,
        current_candidate_sha=head,
        current_review_sha=head,
        current_check_sha=head,
        current_closeout_sha=head,
    )
    assert binding.reconciliation_error(current_head_sha="b" * 40) is not None
    assert binding.exact_head_matches(head)
    assert len(binding.digest()) == 64


def test_exact_sha_binding_rejects_internal_head_mismatch() -> None:
    head = TEST_HEAD_SHA
    with pytest.raises(GovernanceDenied, match="worktree SHA differs"):
        ExactShaBinding(
            repository="Aries-Serpent/_codex_",
            base_branch="0D_base_",
            base_sha=TEST_BASE_SHA,
            head_sha=head,
            worktree_sha="b" * 40,
            candidate_sha=head,
            diff_hash="a" * 64,
        )


def test_authorization_snapshot_digest_is_order_independent(tmp_path) -> None:
    kwargs = {
        "repository": "Aries-Serpent/_codex_",
        "branch": "copilot/session-codespace-baseline-measurement",
        "head_sha": TEST_HEAD_SHA,
        "base_sha": TEST_BASE_SHA,
        "base_branch": "0D_base_",
        "observed_at": "2027-01-01T06:42:42Z",
        "selected_actor": "mbaetiong",
        "selected_source": "CODEX_MASTER_KEY",
        "credential_state": EvidenceState.PASS,
        "live_transport": EvidenceState.PASS,
    }

    first = AuthorizationSnapshot(
        **kwargs,
        operation_permissions={"branch.push": EvidenceState.UNKNOWN, "pull_request.create": EvidenceState.BLOCKED},
    )
    second = AuthorizationSnapshot(
        **kwargs,
        operation_permissions={"pull_request.create": EvidenceState.BLOCKED, "branch.push": EvidenceState.UNKNOWN},
    )

    assert first.digest() == second.digest()


def test_authorization_snapshot_rejects_short_or_malformed_sha(tmp_path) -> None:
    with pytest.raises(GovernanceDenied, match="exact 40-character SHA"):
        AuthorizationSnapshot(
            repository="Aries-Serpent/_codex_",
            branch="copilot/session-codespace-baseline-measurement",
            head_sha="short-head",
            base_sha=TEST_BASE_SHA,
            base_branch="0D_base_",
            observed_at="2027-01-01T06:42:42Z",
            selected_actor="mbaetiong",
            selected_source="CODEX_MASTER_KEY",
            credential_state=EvidenceState.PASS,
            live_transport=EvidenceState.PASS,
        )


def test_authorization_snapshot_rejects_unknown_transport_publication(tmp_path) -> None:
    snapshot = AuthorizationSnapshot(
        repository="Aries-Serpent/_codex_",
        branch="copilot/session-codespace-baseline-measurement",
        head_sha=TEST_HEAD_SHA,
        base_sha=TEST_BASE_SHA,
        base_branch="0D_base_",
        observed_at="2027-01-01T06:42:42Z",
        selected_actor="mbaetiong",
        selected_source="CODEX_MASTER_KEY",
        credential_state=EvidenceState.PASS,
        live_transport=EvidenceState.UNKNOWN,
        operation_permissions={"branch.push": EvidenceState.PASS},
    )

    assert snapshot.publication_permission("branch.push").state is EvidenceState.BLOCKED


def test_governance_config_rejects_symlinked_component(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    outside = tmp_path / "outside.toml"
    outside.write_text("[governance]\nmax_patch_attempts = 1\n", encoding="utf-8")
    (codex_dir / "config.toml").symlink_to(outside)

    plane = GovernanceControlPlane(tmp_path)

    assert plane._governance_config_valid is False
    assert plane.safe_mode is False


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


def test_validate_diff_counts_header_like_hunk_content(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    hunk_lines = [
        "+++ valid-added-content",
        "--- valid-deleted-content",
    ] * 501
    diff = (
        "diff --git a/huge.txt b/huge.txt\n"
        "--- a/huge.txt\n"
        "+++ b/huge.txt\n"
        "@@ -1,1000 +1,1000 @@\n" + "\n".join(hunk_lines)
    )

    with pytest.raises(GovernanceDenied, match="1,000-changed-line"):
        plane.validate_diff(diff)


def test_change_caps_and_diff_hash(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    lines = "\n".join(f"+line-{index}" for index in range(1001))
    diff = "--- a/huge.txt\n+++ b/huge.txt\n@@ -0,0 +1,1001 @@\n" + lines
    with pytest.raises(GovernanceDenied):
        plane.record_patch_attempt(diff)

    header_like_lines = "\n".join(f"+++ line-{index}" for index in range(1001))
    header_like_diff = (
        "diff --git a/huge.txt b/huge.txt\n"
        "--- a/huge.txt\n"
        "+++ b/huge.txt\n"
        "@@ -0,0 +1,1001 @@\n" + header_like_lines
    )
    with pytest.raises(GovernanceDenied, match="1,000-changed-line"):
        plane.validate_diff(header_like_diff)

    files = "\n".join(f"+++ b/file-{index}.txt" for index in range(21))
    with pytest.raises(GovernanceDenied):
        plane.validate_diff(files)


def test_executor_half_open_probe_closes_before_next_command(tmp_path) -> None:
    now = [100.0]
    plane = GovernanceControlPlane(tmp_path)
    plane.executor_circuit._clock = lambda: now[0]
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()
    now[0] += plane.executor_circuit.recovery_seconds + 1

    plane.validate_subprocess(("git", "status"))
    plane.authorize_executor_call()
    plane.record_executor_success()
    plane.validate_subprocess(("git", "diff", "--name-only"))
    plane.authorize_executor_call()

    assert plane.executor_circuit.state == "closed"


def test_task_bounds_allows_elapsed_circuit_without_consuming_probe(tmp_path) -> None:
    now = [100.0]
    plane = GovernanceControlPlane(tmp_path)
    plane.executor_circuit._clock = lambda: now[0]
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()
    now[0] += plane.executor_circuit.recovery_seconds + 1

    plane.assert_task_within_bounds()

    assert plane.executor_circuit.state == "half_open"
    assert plane.executor_circuit.half_open_probe_used is False


def test_governance_config_controls_circuit_limits(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        "[governance]\n"
        'safe_mode = "fail_closed"\n'
        "model_circuit_failures = 1\n"
        "model_circuit_recovery_seconds = 17\n"
        "executor_circuit_failures = 2\n"
        "executor_circuit_recovery_seconds = 19\n",
        encoding="utf-8",
    )

    plane = GovernanceControlPlane(tmp_path)

    assert plane.model_circuit.failure_threshold == 1
    assert plane.model_circuit.recovery_seconds == 17
    assert plane.executor_circuit.failure_threshold == 2
    assert plane.executor_circuit.recovery_seconds == 19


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
        plane.validate_subprocess(("bash", "scripts/ci/arbitrary.sh"))
    with pytest.raises(GovernanceDenied):
        plane.validate_subprocess(("/tmp/git", "status"))


def test_managed_worktree_rejects_dot_dot_traversal(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    traversal = tmp_path / ".codex" / "worktrees" / "task" / ".." / ".." / ".." / "src"

    with pytest.raises(GovernanceDenied, match="managed task root"):
        plane.validate_managed_worktree(traversal)
    with pytest.raises(GovernanceDenied, match="git -C"):
        plane.validate_subprocess(("git", "-C", str(traversal), "status"))


def test_worktree_registration_timeout_reopens_circuit(tmp_path, monkeypatch) -> None:
    now = [100.0]
    plane = GovernanceControlPlane(tmp_path)
    plane.executor_circuit._clock = lambda: now[0]
    for _ in range(plane.executor_circuit.failure_threshold):
        plane.executor_circuit.record_failure()
    now[0] += plane.executor_circuit.recovery_seconds + 1
    worktree = tmp_path / ".codex" / "worktrees" / "timed-out"
    worktree.mkdir(parents=True)
    monkeypatch.setattr(
        "codex.autonomy.control_plane.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd=args[0] if args else "git", timeout=30)
        ),
    )

    with pytest.raises(GovernanceDenied, match="timed out"):
        plane.validate_managed_worktree(worktree)
    assert plane.executor_circuit.state == "open"
    assert plane.executor_circuit.opened_at == now[0]


def test_git_directory_is_constrained_to_repo_or_task_worktree(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(("git", "init", "-b", "main"), cwd=repo, check=True)
    subprocess.run(("git", "config", "user.email", "tests@example.invalid"), cwd=repo, check=True)
    subprocess.run(("git", "config", "user.name", "Test"), cwd=repo, check=True)
    (repo / "sample.txt").write_text("fixture\n", encoding="utf-8")
    subprocess.run(("git", "add", "sample.txt"), cwd=repo, check=True)
    subprocess.run(("git", "commit", "-m", "initial"), cwd=repo, check=True)
    managed = repo / ".codex" / "worktrees" / "task"
    managed.parent.mkdir(parents=True)
    subprocess.run(
        ("git", "worktree", "add", "--detach", str(managed), "HEAD"),
        cwd=repo,
        check=True,
    )
    plane = GovernanceControlPlane(repo)

    assert plane.validate_subprocess(("git", "-C", str(managed), "status"))
    with pytest.raises(GovernanceDenied, match="git -C"):
        plane.validate_subprocess(("git", "-C", "/tmp/other-repo", "status"))


def test_subprocess_environment_scrubs_git_redirection_and_injection(
    tmp_path,
    monkeypatch,
) -> None:
    for name in (
        "GIT_DIR",
        "GIT_CONFIG_KEY_9",
        "GIT_CONFIG_VALUE_9",
        "AWS_SECRET_ACCESS_KEY",
        "PYTHONPATH",
        "LD_PRELOAD",
    ):
        monkeypatch.setenv(name, "untrusted")
    spoof_directory = tmp_path / "spoof-bin"
    spoof_directory.mkdir()
    spoof_git = spoof_directory / "git"
    spoof_git.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    spoof_git.chmod(0o755)
    monkeypatch.setenv("PATH", str(spoof_directory))

    environment = scrub_subprocess_environment()
    git_command = GovernanceControlPlane(tmp_path).validate_subprocess(("git", "status"))

    for name in (
        "GIT_DIR",
        "GIT_CONFIG_KEY_9",
        "GIT_CONFIG_VALUE_9",
        "AWS_SECRET_ACCESS_KEY",
        "PYTHONPATH",
        "LD_PRELOAD",
    ):
        assert name not in environment
    assert environment["GIT_CONFIG_KEY_0"] == "core.hooksPath"
    assert environment["GIT_CONFIG_KEY_1"] == "core.fsmonitor"
    assert environment["PATH"] == "/usr/local/bin:/usr/bin:/bin"
    assert git_command[0] != str(spoof_git)
    assert Path(git_command[0]).is_absolute()


def test_python_module_execution_cannot_be_shadowed_by_worktree(tmp_path) -> None:
    marker = tmp_path / "pytest-spoof-ran"
    (tmp_path / "pytest.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('yes')\n",
        encoding="utf-8",
    )
    plane = GovernanceControlPlane(tmp_path)
    command = plane.validate_subprocess(("pytest", "--version"))
    environment = scrub_subprocess_environment()

    result = subprocess.run(
        command,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )

    assert result.returncode == 0
    assert not marker.exists()
    assert "pytest" in result.stdout.lower()
    assert command[1] == "-P"


def test_python_module_import_path_is_bound_to_worktree(tmp_path) -> None:
    worktree = tmp_path / ".codex" / "worktrees" / "gate-task"
    (worktree / "src").mkdir(parents=True)
    plane = GovernanceControlPlane(tmp_path)

    command = plane.validate_subprocess(
        ("python", "-m", "pytest", "-q"),
        import_root=worktree,
    )
    environment = scrub_subprocess_environment(import_root=worktree)

    assert command[1] == "-P"
    assert environment["PYTHONPATH"] == str(worktree / "src")


def test_python_module_arguments_cannot_escape_worktree(tmp_path) -> None:
    worktree = tmp_path / ".codex" / "worktrees" / "gate-task"
    worktree.mkdir(parents=True)
    plane = GovernanceControlPlane(tmp_path)

    with pytest.raises(GovernanceDenied, match="escapes"):
        plane.validate_subprocess(
            ("python", "-m", "pytest", "-q", "/tmp/outside.py"),
            import_root=worktree,
        )


def test_python_direct_script_resolves_inside_worktree(tmp_path) -> None:
    worktree = tmp_path / ".codex" / "worktrees" / "gate-task"
    script = worktree / "scripts" / "ci" / "bounded.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')\n", encoding="utf-8")
    plane = GovernanceControlPlane(tmp_path)

    command = plane.validate_subprocess(
        ("python", "scripts/ci/bounded.py", "--fixture"),
        import_root=worktree,
    )

    assert command[2] == str(script)


def test_bash_environment_cannot_inject_startup_script(tmp_path, monkeypatch) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    gate_script = scripts / "codex_local_gates.sh"
    gate_script.write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
    marker = tmp_path / "bash-env-ran"
    startup = tmp_path / "startup.sh"
    startup.write_text(f"touch {marker}\n", encoding="utf-8")
    monkeypatch.setenv("BASH_ENV", str(startup))
    command = GovernanceControlPlane(tmp_path).validate_subprocess(
        ("bash", "scripts/codex_local_gates.sh")
    )

    result = subprocess.run(
        command,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=scrub_subprocess_environment(),
    )

    assert result.returncode == 0
    assert not marker.exists()


def test_allowlisted_scripts_bind_to_active_repo(tmp_path) -> None:
    scripts = tmp_path / "scripts"
    (scripts / "ci").mkdir(parents=True)
    python_script = scripts / "ci" / "bounded.py"
    python_script.write_text("print('ok')\n", encoding="utf-8")
    bash_script = scripts / "codex_local_gates.sh"
    bash_script.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    plane = GovernanceControlPlane(tmp_path)

    python_command = plane.validate_subprocess(("python", "scripts/ci/bounded.py", "--fixture"))
    bash_command = plane.validate_subprocess(("bash", "scripts/codex_local_gates.sh"))

    assert python_command[1] == "-I"
    assert python_command[2] == str(python_script)
    assert bash_command[1] == str(bash_script)


def test_timestamped_diff_header_preserves_secret_path_policy(tmp_path) -> None:
    plane = GovernanceControlPlane(tmp_path)
    attempt = plane.validate_diff(
        "diff --git a/.env.local b/.env.local\n"
        "--- /dev/null\n"
        "+++ b/.env.local\t2026-01-01 00:00:00 +0000\n"
        "@@ -0,0 +1 @@\n"
        "+fixture=value\n"
    )

    assert attempt.changed_files == (".env.local",)
    with pytest.raises(GovernanceDenied, match="secret"):
        plane.validate_mutation(attempt.changed_files[0])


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


def test_active_healing_uses_main_repo_script_for_managed_worktree(tmp_path, monkeypatch) -> None:
    from scripts.cognitive import healing_loop

    main_repo = tmp_path / "main"
    worktree = tmp_path / "worktree"
    script = worktree / "scripts" / "ci" / "auto_fix_common_issues.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')\n", encoding="utf-8")
    plane = GovernanceControlPlane(main_repo)
    observed: dict[str, object] = {}

    def observe(command, **kwargs):
        observed["command"] = command
        observed.update(kwargs)
        return 0, ""

    monkeypatch.setattr(healing_loop, "run_cmd", observe)

    result = healing_loop.check_auto_fix(repo_root=worktree, control_plane=plane)

    assert result["status"] == "pass"
    assert observed["command"] == ["python", str(script), "--check-only"]
    assert observed["cwd"] == worktree
    assert observed["control_plane"] is plane


def test_healing_loop_generates_and_integrates_provider_diff(tmp_path, monkeypatch) -> None:
    from scripts.cognitive import healing_loop

    created: list[Path] = []
    observed: dict[str, object] = {}

    class FakeProvider:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def health_check(self) -> bool:
            return True

        def complete(self, request):
            observed["provider_prompt"] = request.prompt
            return type(
                "Response",
                (),
                {
                    "content": (
                        "diff --git a/sample.txt b/sample.txt\n"
                        "--- a/sample.txt\n"
                        "+++ b/sample.txt\n"
                        "@@ -1 +1 @@\n"
                        "-one\n"
                        "+two\n"
                    )
                },
            )()

    class FakePatchEngine:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def apply_candidate_diff(self, worktree: Path, diff_text: str) -> None:
            observed["worktree"] = worktree
            observed["diff"] = diff_text

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.worktree = tmp_path / ".codex" / "worktrees" / "generated"

        def prepare(self, *_args, **_kwargs):
            self.worktree.mkdir(parents=True)
            created.append(self.worktree)
            return self.worktree, "main", "a" * 40

        def commit_worktree(self, worktree: Path, task_id: str) -> str:
            del worktree, task_id
            observed["commit"] = True
            return "b" * 40

        def integrate(self, task_id, worktree, commit_sha, base_sha, **kwargs):
            observed["integrate"] = {
                "task_id": task_id,
                "worktree": str(worktree),
                "commit_sha": commit_sha,
                "base_sha": base_sha,
                "expected_ref": kwargs.get("expected_ref"),
            }
            smoke_check = kwargs.get("smoke_check")
            if callable(smoke_check):
                observed["smoke"] = smoke_check()
            shutil.rmtree(worktree)
            return {"status": "integrated"}

        def cleanup_worktree(self, worktree: Path) -> None:
            if worktree.exists():
                shutil.rmtree(worktree)

    monkeypatch.setattr(healing_loop, "ProfileProvider", FakeProvider)
    monkeypatch.setattr(healing_loop, "DeterministicPatchEngine", FakePatchEngine)
    monkeypatch.setattr(healing_loop, "WorktreeManager", FakeManager)

    def observe_run_cmd(command, **kwargs):
        observed["smoke_command"] = command
        observed["smoke_cwd"] = kwargs.get("cwd")
        return 0, ""

    monkeypatch.setattr(healing_loop, "run_cmd", observe_run_cmd)
    monkeypatch.setattr(
        healing_loop,
        "_run_single_iteration",
        lambda **_kwargs: {"status": "healthy", "checks": [], "failed_count": 0},
    )

    result = healing_loop.run_healing_loop(
        dry_run=False,
        repo_root=tmp_path,
        generate_diff=True,
        mock=True,
        integrate=True,
        task_id="provider-heal",
    )

    assert observed["diff"].startswith("diff --git")
    assert observed["commit"] is True
    assert observed["integrate"]["commit_sha"] == "b" * 40
    assert observed["integrate"]["expected_ref"] == "refs/heads/main"
    assert observed["smoke"] is True
    assert observed["smoke_cwd"] == created[0]
    assert result["integration"]["status"] == "integrated"
    assert created and not created[0].exists()


def test_healing_loop_does_not_integrate_failed_diagnostics(tmp_path, monkeypatch) -> None:
    from scripts.cognitive import healing_loop

    worktree = tmp_path / ".codex" / "worktrees" / "failed-heal"
    observed: dict[str, object] = {}

    class FakeProvider:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def health_check(self) -> bool:
            return True

        def complete(self, request):
            del request
            return type(
                "Response",
                (),
                {
                    "content": (
                        "diff --git a/sample.txt b/sample.txt\n"
                        "--- a/sample.txt\n"
                        "+++ b/sample.txt\n"
                        "@@ -1 +1 @@\n"
                        "-one\n"
                        "+two\n"
                    )
                },
            )()

    class FakePatchEngine:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def apply_candidate_diff(self, candidate_worktree: Path, diff_text: str) -> None:
            del diff_text
            (candidate_worktree / "sample.txt").write_text("two\n", encoding="utf-8")

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def prepare(self, *_args, **_kwargs):
            worktree.mkdir(parents=True)
            return worktree, "main", "a" * 40

        def commit_worktree(self, *_args, **_kwargs) -> str:
            observed["commit"] = True
            return "b" * 40

        def integrate(self, *_args, **_kwargs):
            observed["integrate"] = True
            return {"status": "integrated"}

        def cleanup_worktree(self, candidate_worktree: Path) -> None:
            observed["cleanup"] = True
            if candidate_worktree.exists():
                shutil.rmtree(candidate_worktree)

    monkeypatch.setattr(healing_loop, "ProfileProvider", FakeProvider)
    monkeypatch.setattr(healing_loop, "DeterministicPatchEngine", FakePatchEngine)
    monkeypatch.setattr(healing_loop, "WorktreeManager", FakeManager)
    monkeypatch.setattr(
        healing_loop,
        "_run_single_iteration",
        lambda **_kwargs: {
            "status": "needs_attention",
            "checks": [{"status": "fail", "check": "lint"}],
            "failed_count": 1,
        },
    )

    result = healing_loop.run_healing_loop(
        dry_run=False,
        repo_root=tmp_path,
        generate_diff=True,
        mock=True,
        integrate=True,
        task_id="failed-provider-heal",
    )

    assert result["converged"] is False
    assert result["integration"] == {
        "status": "not_integrated",
        "reason": "healing did not converge",
    }
    assert "integrate" not in observed
    assert observed["cleanup"] is True
    assert not worktree.exists()


def test_active_healing_cleans_worktree_after_iteration_error(tmp_path, monkeypatch) -> None:
    from scripts.cognitive import healing_loop

    monkeypatch.chdir(tmp_path)
    created: list[Path] = []

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.worktree = tmp_path / ".codex" / "worktrees" / "healing-error"

        def prepare(self, *_args, **_kwargs):
            self.worktree.mkdir(parents=True)
            created.append(self.worktree)
            return self.worktree, "main", "a" * 40

        def cleanup_worktree(self, worktree: Path) -> None:
            shutil.rmtree(worktree)

    monkeypatch.setattr(healing_loop, "WorktreeManager", FakeManager)
    monkeypatch.setattr(
        healing_loop,
        "_run_single_iteration",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(GovernanceDenied("circuit open")),
    )

    with pytest.raises(GovernanceDenied, match="circuit open"):
        healing_loop.run_healing_loop(dry_run=False, repo_root=tmp_path)
    assert created and not created[0].exists()


def test_healing_commands_share_executor_circuit(tmp_path, monkeypatch) -> None:
    from scripts.cognitive.healing_loop import run_cmd

    executed: list[str] = []
    plane = GovernanceControlPlane(tmp_path)

    def fail_run(command, **_kwargs):
        executed.append(" ".join(command))
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="forced")

    monkeypatch.setattr("scripts.cognitive.healing_loop.subprocess.run", fail_run)
    for _ in range(plane.executor_circuit.failure_threshold):
        assert run_cmd(["git", "status"], cwd=tmp_path, control_plane=plane)[0] == 1

    with pytest.raises(GovernanceDenied, match="executor circuit"):
        run_cmd(["git", "status"], cwd=tmp_path, control_plane=plane)
    assert len(executed) == plane.executor_circuit.failure_threshold
    assert plane.executor_circuit.state == "open"


def test_healing_command_validates_against_supplied_worktree(tmp_path, monkeypatch) -> None:
    from scripts.cognitive.healing_loop import run_cmd

    script = tmp_path / "scripts" / "ci" / "probe.py"
    script.parent.mkdir(parents=True)
    script.write_text(
        "import os\nprint(os.getenv('GIT_EXTERNAL_DIFF', 'scrubbed'))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", "/tmp/untrusted-diff")

    code, output = run_cmd(["python", str(script)], cwd=tmp_path)

    assert code == 0
    assert "scrubbed" in output.splitlines()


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


def test_legacy_autonomy_namespace_resolves_to_canonical_classes() -> None:
    from aries_serpent_core.autonomy import registry as legacy_registry
    from codex.autonomy import registry as compatibility_registry
    from codex.autonomy.governance import registry as canonical_registry

    assert "codex/autonomy/governance" in Path(canonical_registry.__file__).as_posix()
    assert "aries_serpent_core/autonomy" in Path(legacy_registry.__file__).as_posix()
    assert "codex/autonomy" in Path(compatibility_registry.__file__).as_posix()
    assert compatibility_registry.AutonomyRegistry is canonical_registry.AutonomyRegistry
    assert legacy_registry.AutonomyRegistry is canonical_registry.AutonomyRegistry
