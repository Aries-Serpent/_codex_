"""Gate-chain unit coverage for G0-G5 evidence and rollback semantics."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from codex.autonomy.control_plane import GovernanceDenied
from codex.autonomy.gates import GateResult, GateRunner
from codex.autonomy.worktree import WorktreeManager


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_gate_zero_g4_and_g5_clean_smoke(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(
        ".codex/runs/\n.codex/codex.sqlite\n.codex/*.sqlite-wal\n.codex/*.sqlite-shm\n",
        encoding="utf-8",
    )
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "add", "sample.txt")
    _git(repo, "commit", "-m", "initial")

    with GateRunner(repo, task_id="gate-test") as runner:
        g0 = runner.g0_policy()
        g4 = runner.g4_security()
        g5 = runner.g5_integration(smoke_check=lambda: True)

    assert g0.passed
    assert g4.passed
    assert g5.passed
    assert g5.exit_code == 0


def test_gate_run_records_one_evidence_verified_episode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    (repo / "fixture.txt").write_text("fixture\n", encoding="utf-8")
    _git(repo, "add", "fixture.txt")

    with GateRunner(repo, task_id="learning-run") as runner:
        def result_for(gate: str) -> GateResult:
            result = GateResult(
                gate=gate,
                passed=True,
                exit_code=0,
                evidence_path=repo / ".codex" / "runs" / f"{gate}.json",
                changed_files=("fixture.txt",),
                output_hash="a" * 64,
                started_at="2027-01-01T00:00:00Z",
                finished_at="2027-01-01T00:00:01Z",
                detail="passed",
            )
            runner.results.append(result)
            return result

        for index, method_name in enumerate(
            ("g0_policy", "g1_parse_format", "g2_targeted", "g3_full", "g4_security", "g5_integration")
        ):
            monkeypatch.setattr(
                runner,
                method_name,
                lambda *args, _index=index, **kwargs: result_for(f"G{_index}"),
            )
        results = runner.run()
        episodes = runner.db.connection.execute(
            "SELECT gate_verified, success FROM episodes WHERE task_id = ?",
            ("learning-run",),
        ).fetchall()

    assert len(results) == 6
    assert len(episodes) == 1
    assert episodes[0]["gate_verified"] == 1
    assert episodes[0]["success"] == 1


def test_gate_two_uses_package_changed_file_route(tmp_path, monkeypatch) -> None:
    import codex.autonomy.gates as gates_module

    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    target = repo / "tests" / "autonomy" / "test_selected.py"
    target.parent.mkdir(parents=True)
    target.write_text("def test_route():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(
        gates_module,
        "route_files",
        lambda _files: {
            "primary_tests": ["tests/autonomy/test_selected.py"],
            "components": ["autonomy_doctor"],
        },
        raising=False,
    )

    with GateRunner(repo, task_id="route-g2") as runner:
        runner.changed_files = ("src/codex/autonomy/doctor.py",)
        commands: list[tuple[str, ...]] = []

        def capture(_gate, command, **_kwargs):
            commands.append(tuple(command))
            return 0, "ok"

        monkeypatch.setattr(runner, "_run_command", capture)
        result = runner.g2_targeted()

    assert result.passed
    assert commands == [
        (
            "python",
            "-m",
            "pytest",
            "-q",
            "tests/autonomy/test_selected.py",
        )
    ]


def test_gate_three_uses_compact_smoke_by_default(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    for relative in (
        "tests/autonomy/test_dual_mode_control_plane.py",
        "tests/autonomy/test_dual_mode_gates.py",
    ):
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def test_fixture():\n    pass\n", encoding="utf-8")
    with GateRunner(repo, task_id="compact-smoke") as runner:
        commands: list[tuple[str, ...]] = []
        monkeypatch.setattr(
            runner,
            "_run_command",
            lambda _gate, command, **_kwargs: (commands.append(tuple(command)) or 0, "ok"),
        )
        result = runner.g3_full()

    assert result.passed
    assert commands and "tests" not in commands[0]
    assert len([item for item in commands[0] if item.startswith("tests/")]) <= 2


def test_gate_three_broad_suite_requires_explicit_opt_in(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with GateRunner(repo, task_id="broad-smoke", full_suite=True) as runner:
        commands: list[tuple[str, ...]] = []
        monkeypatch.setattr(
            runner,
            "_run_command",
            lambda _gate, command, **_kwargs: (commands.append(tuple(command)) or 0, "ok"),
        )
        result = runner.g3_full()

    assert result.passed
    assert commands and "tests" in commands[0]
    assert "-n" in commands[0]
    assert commands[0][commands[0].index("-n") + 1] == "2"


def test_gate_evidence_hard_stops_resource_budget(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    monkeypatch.setattr(
        "codex.autonomy.verification.resources.process_system_rss",
        lambda: (1, 1),
    )
    with GateRunner(repo, task_id="resource-stop") as runner:
        monkeypatch.setattr(
            runner.resource_guard,
            "require",
            lambda: (_ for _ in ()).throw(GovernanceDenied("system RSS exceeds 12 GiB")),
        )
        result = runner.g0_policy()

    assert not result.passed
    assert result.exit_code == 31
    assert "resource budget failed" in result.detail


def test_gate_zero_rejects_invalid_revision_and_untracked_over_caps(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", "sample.txt")
    _git(repo, "commit", "-m", "initial")

    with GateRunner(repo, task_id="invalid-base", base_sha="not-a-commit") as runner:
        g0 = runner.g0_policy()
    assert not g0.passed
    assert "invalid base/head revision" in g0.detail

    with GateRunner(repo, task_id="invalid-head", head_sha="not-a-commit") as runner:
        g0 = runner.g0_policy()
    assert not g0.passed
    assert "invalid base/head revision" in g0.detail

    (repo / "huge.txt").write_text(
        "".join(f"line-{index}\n" for index in range(1001)),
        encoding="utf-8",
    )
    with GateRunner(repo, task_id="line-cap") as runner:
        g0 = runner.g0_policy()
        assert "huge.txt" in g0.changed_files
    assert not g0.passed
    assert "changed-line limit exceeded" in g0.detail


def test_gate_zero_does_not_double_count_staged_lines_without_base(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "sample.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    (repo / "staged.txt").write_text(
        "".join(f"line-{index}\n" for index in range(600)), encoding="utf-8"
    )
    _git(repo, "add", "staged.txt")

    with GateRunner(repo, task_id="no-base-staged") as runner:
        g0 = runner.g0_policy()

    assert g0.passed


def test_gate_four_marker_outside_fixture_is_scanned(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "config.py").write_text(
        'token="real-credential"  # pragma: allowlist secret\n', encoding="utf-8"
    )
    _git(repo, "add", ".gitignore", "config.py")
    _git(repo, "commit", "-m", "credential fixture")

    with GateRunner(repo, task_id="outside-fixture-marker") as runner:
        runner.changed_files = ("config.py",)
        g4 = runner.g4_security()

    assert not g4.passed


def test_gate_preserves_git_filenames_with_edge_whitespace(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "initial.txt").write_text("initial\n", encoding="utf-8")
    _git(repo, "add", "initial.txt")
    _git(repo, "commit", "-m", "initial")
    filename = " leading and trailing.txt "
    (repo / filename).write_text("fixture\n", encoding="utf-8")

    with GateRunner(repo, task_id="nul-path") as runner:
        assert filename in runner.changed_files


def test_gate_preserves_literal_backslash_and_counts_lines(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "initial.txt").write_text("initial\n", encoding="utf-8")
    _git(repo, "add", "initial.txt")
    _git(repo, "commit", "-m", "initial")
    filename = r"payload\safe.txt"
    (repo / filename).write_text(
        "".join(f"line-{index}\n" for index in range(1001)), encoding="utf-8"
    )

    with GateRunner(repo, task_id="backslash-path") as runner:
        assert filename in runner.changed_files
        assert runner.changed_line_count >= 1001
        assert not runner.g0_policy().passed


def test_gate_rejects_control_characters_without_losing_filename(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "initial.txt").write_text("initial\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "initial.txt")
    _git(repo, "commit", "-m", "initial")
    filename = "line\nbreak.txt"
    (repo / filename).write_text("fixture\n", encoding="utf-8")

    with GateRunner(repo, task_id="control-path") as runner:
        assert filename in runner.changed_files
        result = runner.g0_policy()
        assert not result.passed
        assert "control characters" in result.detail


def test_gate_rejects_unmanaged_worktree_cwd(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(GovernanceDenied, match="managed task root"):
        GateRunner(repo, task_id="outside-worktree", worktree=outside)


def test_gate_rejects_option_like_revisions(tmp_path) -> None:
    with pytest.raises(GovernanceDenied, match="safe repository reference"):
        GateRunner(tmp_path, task_id="option-revision", base_sha="--output=/tmp/escape")


def test_gate_binds_reviewed_head_to_worktree_integration_commit(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, _branch, _recorded_base = manager.prepare("head-bind", base_sha=base)
    (worktree / "sample.txt").write_text("two\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "head-bind")

    with GateRunner(
        repo,
        task_id="head-bind",
        base_sha=base,
        head_sha=base,
        worktree=worktree,
        commit_sha=commit_sha,
    ) as runner:
        assert runner.changed_files_error and "differ" in runner.changed_files_error

    with GateRunner(
        repo,
        task_id="missing-base",
        head_sha=commit_sha,
        worktree=worktree,
        commit_sha=commit_sha,
    ) as runner:
        assert not runner.g0_policy().passed
        assert not runner.g5_integration(smoke_check=lambda: True).passed

    manager.cleanup_worktree(worktree)


def test_gate_g5_uses_original_prepared_worktree_manager(tmp_path, monkeypatch) -> None:
    import codex.autonomy.gates as gates_module

    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    manager = WorktreeManager(repo)
    worktree, branch, _recorded_base = manager.prepare("prepared-binding", base_sha=base)
    (worktree / "sample.txt").write_text("two\n", encoding="utf-8")
    commit_sha = manager.commit_worktree(worktree, "prepared-binding")

    def reject_fresh_manager(*_args, **_kwargs):
        raise AssertionError("GateRunner must use the prepared worktree manager")

    monkeypatch.setattr(gates_module, "WorktreeManager", reject_fresh_manager)

    with GateRunner(
        repo,
        task_id="missing-manager-binding",
        base_sha=base,
        head_sha=commit_sha,
        worktree=worktree,
        commit_sha=commit_sha,
        expected_ref=f"refs/heads/{branch}",
    ) as missing_manager:
        missing_result = missing_manager.g5_integration(smoke_check=lambda: True)

    assert not missing_result.passed

    with GateRunner(
        repo,
        task_id="prepared-binding",
        base_sha=base,
        head_sha=commit_sha,
        worktree=worktree,
        commit_sha=commit_sha,
        worktree_manager=manager,
        expected_ref=f"refs/heads/{branch}",
    ) as runner:
        result = runner.g5_integration(smoke_check=lambda: True)

    assert result.passed
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == commit_sha


def test_gate_zero_counts_staged_lines_when_base_is_supplied(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "sample.txt").write_text(
        "".join(f"line-{index}\n" for index in range(1001)),
        encoding="utf-8",
    )
    _git(repo, "add", "sample.txt")

    with GateRunner(repo, task_id="staged-cap", base_sha=base, head_sha=base) as runner:
        g0 = runner.g0_policy()

    assert not g0.passed
    assert "changed-line limit exceeded" in g0.detail


def test_gate_subprocess_environment_excludes_credentials(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CODEX_MASTER_KEY", "master-test")
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "copilot-test")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "private-test")

    with GateRunner(tmp_path, task_id="credential-scrub") as runner:
        environment = runner._offline_env()

    assert "CODEX_MASTER_KEY" not in environment
    assert "COPILOT_GITHUB_TOKEN" not in environment
    assert "GITHUB_APP_PRIVATE_KEY" not in environment


def test_gate_evidence_rejects_symlinked_runtime_directory(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "sample.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "sample.txt")
    _git(repo, "commit", "-m", "initial")
    outside = tmp_path / "outside"
    outside.mkdir()

    with GateRunner(repo, task_id="evidence-symlink") as runner:
        (repo / ".codex" / "runs").symlink_to(outside, target_is_directory=True)
        with pytest.raises(GovernanceDenied, match="symlink"):
            runner.g0_policy()

    assert not (outside / "evidence-symlink" / "G0.json").exists()


def test_gate_four_uses_exact_path_components_and_allowlist(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text(".codex/\n", encoding="utf-8")
    (repo / "credentials-guide.txt").write_text(
        'example = "not-a-real-secret"\n',
        encoding="utf-8",
    )
    fixture_dir = repo / "tests" / "fixtures"
    fixture_dir.mkdir(parents=True)
    (fixture_dir / "credentials-legacy.txt").write_text(
        'password = "fixture-only-value"  # pragma: allowlist secret\n',
        encoding="utf-8",
    )
    _git(
        repo, "add", ".gitignore", "credentials-guide.txt", "tests/fixtures/credentials-legacy.txt"
    )
    _git(repo, "commit", "-m", "g4 fixture")

    with GateRunner(repo, task_id="g4-paths") as runner:
        runner.changed_files = (
            "credentials-guide.txt",
            "tests/fixtures/credentials-legacy.txt",
        )
        g4 = runner.g4_security()

    assert g4.passed


def test_gate_four_fails_closed_for_unreadable_changed_file(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "fixture.txt"
    target.write_text("fixture\n", encoding="utf-8")
    original_read_text = Path.read_text

    def denied_read_text(path: Path, *args, **kwargs):
        if path == target:
            raise OSError("forced unreadable")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied_read_text)

    with GateRunner(repo, task_id="g4-unreadable") as runner:
        runner.changed_files = ("fixture.txt",)
        g4 = runner.g4_security()

    assert not g4.passed
    assert "unreadable changed file" in g4.detail


def test_gate_four_rejects_invalid_lockfile(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "package-lock.json").write_text("{invalid", encoding="utf-8")
    _git(repo, "add", "package-lock.json")
    _git(repo, "commit", "-m", "lock")

    with GateRunner(repo, task_id="lockfile") as runner:
        runner.changed_files = ("package-lock.json",)
        g4 = runner.g4_security()
    assert not g4.passed
    assert "invalid JSON lockfile" in g4.detail
