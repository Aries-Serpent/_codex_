"""Profile-aware doctor and unified CLI tests."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import codex.autonomy.cli as autonomy_cli
import codex.autonomy.doctor as autonomy_doctor
from codex.autonomy.cli import doctor_command, init_command
from codex.autonomy.cli import main as unified_main
from codex.autonomy.control_plane import CREDENTIAL_ENV_NAMES
from codex.autonomy.doctor import (
    HardwareProbeResult,
    doctor_codespace,
    doctor_strict_offline,
)
from codex.autonomy.provider import GenerationResponse


class MockCodespaceResourceProbe:
    def __init__(
        self,
        *,
        cpu_count: int | None = 8,
        memory_total_bytes: int | None = 16_000_000_000,
        memory_available_bytes: int | None = 8 * 1024**3,
        disk_total_bytes: int | None = 32_000_000_000,
        disk_free_bytes: int | None = 20 * 1024**3,
    ) -> None:
        self.capacity = SimpleNamespace(
            cpu_count=cpu_count,
            memory_total_bytes=memory_total_bytes,
            memory_available_bytes=memory_available_bytes,
            disk_total_bytes=disk_total_bytes,
            disk_free_bytes=disk_free_bytes,
        )

    def probe(self) -> SimpleNamespace:
        return self.capacity


class MockHardwareProbe:
    def __init__(self, *, network_isolated: bool = True) -> None:
        self.network_isolated = network_isolated

    def probe(self) -> HardwareProbeResult:
        return HardwareProbeResult(
            peak_vram_gb=12.0,
            gpu_layers=-1,
            cpu_offload=0,
            kv_cache_fit=True,
            nvme_free_gb=200.0,
            ram_free_gb=16.0,
            network_isolated=self.network_isolated,
        )


def _write_offline_config(repo: Path, gguf: Path) -> None:
    codex_dir = repo / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(gguf.read_bytes()).hexdigest()
    (codex_dir / "config.toml").write_text(
        "[governance]\n"
        'safe_mode = "fail_closed"\n\n'
        "[profiles.offline-workstation]\n"
        'llm_endpoint = "http://127.0.0.1:8080/v1"\n'
        'unix_socket = ""\n'
        'context = "16k"\n'
        "gpu_layers = -1\n"
        "cpu_offload = 0\n\n"
        "[profiles.offline-workstation.model]\n"
        'repository = "local/mock-14b"\n'
        'filename = "mock-14b-Q4_K_M.gguf"\n'
        f'sha256 = "{digest}"\n'
        f'local_path = "{gguf.relative_to(repo).as_posix()}"\n',
        encoding="utf-8",
    )


def test_codespace_doctor_passes_with_local_resources(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        autonomy_doctor,
        "_package_import_smoke",
        lambda: (True, "isolated package import fixture passed"),
    )
    marker = tmp_path / "hook-ran"
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    pre_commit = hooks / "pre-commit"
    pre_commit.write_text(f"#!/bin/sh\ntouch {marker}\nexit 99\n", encoding="utf-8")
    pre_commit.chmod(0o755)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.hooksPath")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(hooks))
    subprocess.run(
        ("git", "init", "-b", "main"),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    (tmp_path / "scripts" / "ci" / "test_impact.py").write_text(
        "# unit fixture\n",
        encoding="utf-8",
    )
    (tmp_path / "scripts" / "ci" / "verify_secrets_baseline.py").write_text(
        "# unit fixture\n",
        encoding="utf-8",
    )
    report = doctor_codespace(tmp_path, resource_probe=MockCodespaceResourceProbe())
    assert report.profile == "github-codespace-4c"
    assert report.exit_code == 0
    assert report.passed
    assert not marker.exists()


def test_codespace_doctor_rejects_undersized_measured_capacity(tmp_path) -> None:
    class TinyCodespaceProbe:
        def probe(self) -> SimpleNamespace:
            return SimpleNamespace(
                cpu_count=2,
                memory_total_bytes=8 * 1024**3,
                memory_available_bytes=6 * 1024**3,
                disk_total_bytes=32 * 1024**3,
                disk_free_bytes=20 * 1024**3,
            )

    report = doctor_codespace(tmp_path, resource_probe=TinyCodespaceProbe())

    assert report.profile == "github-codespace-4c"
    cpu = next(check for check in report.checks if check.name == "measured_cpu_capacity")
    memory = next(check for check in report.checks if check.name == "measured_memory_capacity")
    assert cpu.passed is False
    assert memory.passed is False
    assert report.exit_code == 40


def test_codespace_doctor_accepts_larger_machine_without_raising_ceilings(tmp_path) -> None:
    report = doctor_codespace(
        tmp_path,
        resource_probe=MockCodespaceResourceProbe(
            cpu_count=32,
            memory_total_bytes=128 * 1024**3,
            memory_available_bytes=96 * 1024**3,
            disk_total_bytes=200 * 1024**3,
            disk_free_bytes=176 * 1024**3,
        ),
    )

    resource_checks = {
        "measured_cpu_capacity",
        "measured_memory_capacity",
        "codespace_disk_headroom",
        "codespace_ram_headroom",
    }
    assert all(check.passed for check in report.checks if check.name in resource_checks)
    worker = next(check for check in report.checks if check.name == "codespace_worker_cap")
    rss = next(check for check in report.checks if check.name == "peak_rss_policy")
    assert worker.detail.endswith("maximum 4)")
    assert "ceiling 12 GiB" in rss.detail


def test_codespace_doctor_fails_closed_on_unknown_measurements(tmp_path) -> None:
    report = doctor_codespace(
        tmp_path,
        resource_probe=MockCodespaceResourceProbe(
            cpu_count=None,
            memory_total_bytes=None,
            memory_available_bytes=None,
            disk_total_bytes=None,
            disk_free_bytes=None,
        ),
    )

    for check_name in (
        "measured_cpu_capacity",
        "measured_memory_capacity",
        "codespace_disk_headroom",
        "codespace_ram_headroom",
    ):
        assert not next(check for check in report.checks if check.name == check_name).passed
    assert report.exit_code == 40


def test_codespace_doctor_rejects_less_than_eight_gib_disk(tmp_path) -> None:
    report = doctor_codespace(
        tmp_path,
        resource_probe=MockCodespaceResourceProbe(disk_free_bytes=int(7.9 * 1024**3)),
    )

    disk = next(check for check in report.checks if check.name == "codespace_disk_headroom")
    assert not disk.passed
    assert "minimum 8 GiB" in disk.detail


def test_codespace_doctor_enforces_normal_storage_ceiling(tmp_path) -> None:
    report = doctor_codespace(
        tmp_path,
        resource_probe=MockCodespaceResourceProbe(
            disk_total_bytes=40 * 1024**3,
            disk_free_bytes=15 * 1024**3,
        ),
    )

    storage = next(check for check in report.checks if check.name == "codespace_storage_ceiling")
    assert not storage.passed
    assert "ceiling 24 GiB" in storage.detail


def test_strict_offline_mocked_probe_passes(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    subprocess.run(
        ("git", "init", "-b", "main"),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    (tmp_path / "scripts" / "ci" / "test_impact.py").write_text(
        "# unit fixture\n",
        encoding="utf-8",
    )
    gguf = tmp_path / "models" / "mock-14b-Q4_K_M.gguf"
    gguf.parent.mkdir()
    gguf.write_bytes(b"deterministic mocked GGUF bytes")
    _write_offline_config(tmp_path, gguf)

    for name in (
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "CODEX_MASTER_KEY",
        "CODEX_BACKUP_KEY",
        "OPENAI_API_KEY",
        "SPARK_API_KEY",
        "ANTHROPIC_API_KEY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")

    report = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    assert report.exit_code == 0
    assert report.passed

    config_path = tmp_path / ".codex" / "config.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            'safe_mode = "fail_closed"', 'safe_mode = "false"'
        ),
        encoding="utf-8",
    )
    rejected = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    governance = next(check for check in rejected.checks if check.name == "governance_fail_closed")
    assert not rejected.passed
    assert not governance.passed


def test_strict_offline_requires_network_isolation_measurement(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)

    report = doctor_strict_offline(
        tmp_path,
        hardware_probe=MockHardwareProbe(network_isolated=False),
    )
    network_check = next(
        check for check in report.checks if check.name == "verification_network_isolation"
    )
    assert not network_check.passed


def test_strict_offline_live_cli_is_fail_closed(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    exit_code = doctor_command(["--strict-offline", "--json"])
    assert exit_code == 40


def test_init_rejects_symlinked_runtime_directory(tmp_path, monkeypatch) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".codex").symlink_to(outside, target_is_directory=True)
    monkeypatch.chdir(tmp_path)

    assert init_command(["--profile", "codespace", "--json"]) == 20
    assert not any(outside.iterdir())


def test_init_defaults_to_bounded_codespace_profile(tmp_path, monkeypatch) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=False)
    monkeypatch.chdir(tmp_path)

    assert init_command(["--json"]) == 0
    config_text = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert 'profile = "github-codespace-4c"' in config_text
    assert "[profiles.github-codespace-4c]" in config_text
    assert "disk_free_min_gb = 8" in config_text
    assert "max_rss_mib = 12288" in config_text
    assert 'default_context = "8k"' in config_text


def test_init_command_creates_unified_database(tmp_path, monkeypatch) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=False)
    monkeypatch.chdir(tmp_path)
    assert init_command(["--profile", "offline-workstation", "--json"]) == 0
    config_text = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert 'profile = "offline-workstation"' in config_text
    assert (tmp_path / ".codex" / "codex.sqlite").is_file()


def test_heal_command_releases_task_lease(monkeypatch, tmp_path) -> None:
    events: list[str] = []

    class FakeEngine:
        def __init__(self, _root, **kwargs):
            events.append(f"init:{kwargs['task_id']}")

        def acquire(self, **_kwargs) -> bool:
            events.append("acquire")
            return True

        def release(self, *, state: str) -> bool:
            events.append(f"release:{state}")
            return True

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(autonomy_cli, "AutonomyEngine", FakeEngine)
    monkeypatch.setattr(
        autonomy_cli,
        "_heal_command_impl",
        lambda argv: 0 if "--task-id" in argv else 10,
        raising=False,
    )
    monkeypatch.chdir(tmp_path)

    assert autonomy_cli.heal_command(["--task-id", "heal-lease", "--json"]) == 0
    assert events == ["init:heal-lease", "acquire", "release:verified", "close"]


def test_heal_integrate_without_patch_cleans_detached_worktree(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    created: list[Path] = []

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.worktree = tmp_path / ".codex" / "worktrees" / "no-patch"

        def prepare(self, *_args, **_kwargs):
            self.worktree.mkdir(parents=True)
            created.append(self.worktree)
            return self.worktree, "main", "a" * 40

        def cleanup_worktree(self, worktree: Path) -> None:
            shutil.rmtree(worktree)

    class FakeResult:
        def __init__(self, gate: str) -> None:
            self.gate = gate
            self.passed = True

        def as_dict(self) -> dict[str, object]:
            return {"gate": self.gate, "passed": True}

    class FakeGateRunner:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def run(self):
            return [FakeResult(gate) for gate in ("G0", "G1", "G2", "G3", "G4", "G5")]

    monkeypatch.setattr(autonomy_cli, "WorktreeManager", FakeManager)
    monkeypatch.setattr(autonomy_cli, "GateRunner", FakeGateRunner)

    assert autonomy_cli.heal_command(["--integrate", "--json"]) == 0
    assert created and not created[0].exists()


def test_heal_generate_diff_uses_profile_provider_and_patch_engine(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    created: list[Path] = []

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.worktree = tmp_path / ".codex" / "worktrees" / "generated"

        def prepare(self, *_args, **_kwargs):
            self.worktree.mkdir(parents=True)
            created.append(self.worktree)
            return self.worktree, "main", "a" * 40

        def commit_worktree(self, worktree: Path, task_id: str) -> str:
            del worktree, task_id
            return "b" * 40

        def cleanup_worktree(self, worktree: Path) -> None:
            shutil.rmtree(worktree)

    class FakePatchEngine:
        def __init__(self, *_args, **_kwargs) -> None:
            self.applied: str | None = None

        def apply_candidate_diff(self, worktree: Path, diff_text: str) -> None:
            del worktree
            self.applied = diff_text

    class FakeProvider:
        def __init__(self, *_args, **_kwargs) -> None:
            self.requested = False

        def health_check(self) -> bool:
            return True

        def complete(self, request):
            del request
            self.requested = True
            return GenerationResponse(
                content=(
                    "diff --git a/sample.txt b/sample.txt\n"
                    "--- a/sample.txt\n"
                    "+++ b/sample.txt\n"
                    "@@ -1 +1 @@\n"
                    "-one\n"
                    "+two\n"
                ),
                model="mock",
                usage={"prompt_tokens": 1, "completion_tokens": 10, "total_tokens": 11},
                provider="mock",
            )

    class FakeGateRunner:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def run(self):
            return [
                type(
                    "R",
                    (),
                    {
                        "gate": gate,
                        "passed": True,
                        "as_dict": lambda self: {"gate": self.gate, "passed": True},
                    },
                )()
                for gate in ("G0", "G1", "G2", "G3", "G4", "G5")
            ]

    monkeypatch.setattr(autonomy_cli, "WorktreeManager", FakeManager)
    monkeypatch.setattr(autonomy_cli, "DeterministicPatchEngine", FakePatchEngine)
    monkeypatch.setattr(autonomy_cli, "ProfileProvider", FakeProvider)
    monkeypatch.setattr(autonomy_cli, "GateRunner", FakeGateRunner)

    assert autonomy_cli.heal_command(["--generate-diff", "--mock", "--integrate", "--json"]) == 0
    assert created


def test_heal_cleans_worktree_on_invalid_patch_utf8(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    created: list[Path] = []

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.worktree = tmp_path / ".codex" / "worktrees" / "invalid-utf8"

        def prepare(self, *_args, **_kwargs):
            self.worktree.mkdir(parents=True)
            created.append(self.worktree)
            return self.worktree, "main", "a" * 40

        def rollback(self, _task_id, worktree, _base_sha, **_kwargs):
            shutil.rmtree(worktree)
            return tmp_path / "rollback.json"

    patch_file = tmp_path / "invalid.patch"
    patch_file.write_bytes(b"\xff\xfe\x00")
    monkeypatch.setattr(autonomy_cli, "WorktreeManager", FakeManager)

    assert autonomy_cli.heal_command(["--patch-file", str(patch_file), "--json"]) == 30


def test_heal_patch_file_outside_repository_is_rejected(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    outside = tmp_path.parent / "outside.patch"
    outside.write_text("diff --git a/a b/a\n", encoding="utf-8")

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def prepare(self, *_args, **_kwargs):
            worktree = tmp_path / ".codex" / "worktrees" / "outside-patch"
            worktree.mkdir(parents=True)
            return worktree, "main", "a" * 40

        def rollback(self, _task_id, worktree, _base_sha, **_kwargs):
            shutil.rmtree(worktree)
            return tmp_path / "rollback.json"

    monkeypatch.setattr(autonomy_cli, "WorktreeManager", FakeManager)

    assert autonomy_cli.heal_command(["--patch-file", str(outside), "--json"]) == 30


def test_heal_cleans_worktree_on_unexpected_gate_runtime_error(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    created: list[Path] = []

    class FakeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.worktree = tmp_path / ".codex" / "worktrees" / "runtime-error"

        def prepare(self, *_args, **_kwargs):
            self.worktree.mkdir(parents=True)
            created.append(self.worktree)
            return self.worktree, "main", "a" * 40

        def cleanup_worktree(self, worktree: Path) -> None:
            shutil.rmtree(worktree)

    class FailingGateRunner:
        def __init__(self, *_args, **_kwargs) -> None:
            raise sqlite3.OperationalError("database unavailable")

    monkeypatch.setattr(autonomy_cli, "WorktreeManager", FakeManager)
    monkeypatch.setattr(autonomy_cli, "GateRunner", FailingGateRunner)

    with pytest.raises(sqlite3.OperationalError, match="database unavailable"):
        autonomy_cli.heal_command(["--json"])
    assert created and not created[0].exists()


def test_caches_command_reports_without_deleting(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(
        autonomy_cli,
        "build_cache_report",
        lambda *_args, **_kwargs: {
            "resources": {"heavy_setup_allowed": True},
            "caches": [],
        },
        raising=False,
    )
    monkeypatch.chdir(tmp_path)

    assert autonomy_cli.main(["caches", "report", "--json"]) == 0
    report = __import__("json").loads(capsys.readouterr().out)
    assert report["resources"]["heavy_setup_allowed"] is True


def test_verify_command_owns_and_releases_task_lease(monkeypatch, tmp_path, capsys) -> None:
    events: list[str] = []

    class FakeEngine:
        def __init__(self, _root, **kwargs):
            events.append(f"init:{kwargs['task_id']}")

        def acquire(self, **_kwargs) -> bool:
            events.append("acquire")
            return True

        def release(self, *, state: str) -> bool:
            events.append(f"release:{state}")
            return True

        def close(self) -> None:
            events.append("close")

    class FakeGateRunner:
        def __init__(self, *_args, **_kwargs) -> None:
            events.append("runner")

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def run(self):
            return [
                type(
                    "Result",
                    (),
                    {
                        "gate": gate,
                        "passed": True,
                        "exit_code": 0,
                        "as_dict": lambda self: {
                            "gate": self.gate,
                            "passed": True,
                            "exit_code": 0,
                        },
                    },
                )()
                for gate in ("G0", "G1", "G2", "G3", "G4", "G5")
            ]

    monkeypatch.setattr(autonomy_cli, "AutonomyEngine", FakeEngine, raising=False)
    monkeypatch.setattr(autonomy_cli, "GateRunner", FakeGateRunner)
    monkeypatch.chdir(tmp_path)

    assert autonomy_cli.verify_command(["--task-id", "lease-task", "--json"]) == 0
    capsys.readouterr()
    assert events == ["init:lease-task", "acquire", "runner", "release:verified", "close"]


def test_daemon_once_runs_one_cycle_and_releases_lease(monkeypatch, tmp_path, capsys) -> None:
    events: list[str] = []

    class FakeEngine:
        def __init__(self, _root, **_kwargs):
            events.append("init")

        def acquire(self, **_kwargs) -> bool:
            events.append("acquire")
            return True

        def release(self, *, state: str) -> bool:
            events.append(f"release:{state}")
            return True

        def close(self) -> None:
            events.append("close")

    class FakeGateRunner:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def run(self):
            events.append("cycle")
            return [
                type(
                    "Result",
                    (),
                    {
                        "gate": gate,
                        "passed": True,
                        "as_dict": lambda self: {"gate": self.gate, "passed": True},
                    },
                )()
                for gate in ("G0", "G1", "G2", "G3", "G4", "G5")
            ]

    monkeypatch.setattr(autonomy_cli, "AutonomyEngine", FakeEngine)
    monkeypatch.setattr(autonomy_cli, "GateRunner", FakeGateRunner)
    monkeypatch.chdir(tmp_path)

    assert autonomy_cli.daemon_command(["--once", "--json"]) == 0
    capsys.readouterr()
    assert events == ["init", "acquire", "cycle", "release:verified", "close"]


def test_unified_help_returns_success(capsys) -> None:
    assert unified_main(["--help"]) == 0
    assert "{init,doctor,verify,heal,daemon,setup,ui,caches}" in capsys.readouterr().out


def test_setup_and_ui_commands_route_through_package_implementation(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        autonomy_cli,
        "setup_lane",
        lambda root, lane: {"root": str(root), "lane": lane, "ok": True},
    )
    monkeypatch.setattr(
        autonomy_cli,
        "start_ui_services",
        lambda root: {"root": str(root), "started": True, "bind_host": "127.0.0.1"},
    )
    monkeypatch.chdir(Path(__file__).resolve().parents[2])

    assert unified_main(["setup", "ui", "--json"]) == 0
    setup_report = __import__("json").loads(capsys.readouterr().out)
    assert setup_report["lane"] == "ui"
    assert unified_main(["ui", "start", "--json"]) == 0
    ui_report = __import__("json").loads(capsys.readouterr().out)
    assert ui_report["bind_host"] == "127.0.0.1"


def test_strict_offline_rejects_model_in_symlinked_directory(tmp_path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    model = outside / "model.gguf"
    model.write_bytes(b"mock model")
    (tmp_path / "models").symlink_to(outside, target_is_directory=True)
    linked_model = tmp_path / "models" / "model.gguf"
    _write_offline_config(tmp_path, linked_model)

    report = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    model_check = next(check for check in report.checks if check.name == "pinned_model_metadata")
    assert not model_check.passed


def test_strict_offline_rejects_symlinked_model(tmp_path) -> None:
    model = tmp_path / "models" / "model.gguf"
    model.parent.mkdir()
    model.write_bytes(b"mock model")
    link = tmp_path / "models" / "linked.gguf"
    link.symlink_to(model)
    _write_offline_config(tmp_path, link)

    report = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    model_check = next(check for check in report.checks if check.name == "pinned_model_metadata")
    assert not model_check.passed


def test_strict_offline_rejects_copilot_credential_family(tmp_path, monkeypatch) -> None:
    for name in (
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "CODEX_MASTER_KEY",
        "CODEX_BACKUP_KEY",
        "OPENAI_API_KEY",
        "SPARK_API_KEY",
        "ANTHROPIC_API_KEY",
        "COPILOT_GITHUB_TOKEN",
        "GITHUB_APP_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "ghp_test_value")  # pragma: allowlist secret

    report = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    credential_check = next(
        check for check in report.checks if check.name == "zero_github_cloud_credentials"
    )
    assert not credential_check.passed


@pytest.mark.parametrize(
    "credential_name",
    (
        "AZURE_OPENAI_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "HF_TOKEN",
        "NPM_TOKEN",
    ),
)
def test_strict_offline_rejects_all_scrubbed_credential_families(
    tmp_path,
    monkeypatch,
    credential_name,
) -> None:
    for name in CREDENTIAL_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(credential_name, "fixture-value")  # pragma: allowlist secret

    report = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    credential_check = next(
        check for check in report.checks if check.name == "zero_github_cloud_credentials"
    )
    assert not credential_check.passed
    assert credential_name in credential_check.detail


def test_doctor_rejects_malformed_toml_without_defaults(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text("[profiles\n", encoding="utf-8")

    for report in (
        doctor_codespace(tmp_path),
        doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe()),
    ):
        config_check = next(
            check for check in report.checks if check.name == "config_syntax_and_profile"
        )
        assert not config_check.passed
        assert report.exit_code == 40


def test_doctor_requires_exact_toml_numeric_types(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        '[profiles.codespace]\nworkers = "4"\n\n'
        "[profiles.offline-workstation]\n"
        "gpu_layers = -1.0\n"
        "cpu_offload = false\n",
        encoding="utf-8",
    )

    codespace = doctor_codespace(tmp_path)
    worker_check = next(check for check in codespace.checks if check.name == "codespace_worker_cap")
    offline = doctor_strict_offline(tmp_path, hardware_probe=MockHardwareProbe())
    offload_check = next(
        check for check in offline.checks if check.name == "gpu_layers_zero_cpu_offload"
    )

    assert not worker_check.passed
    assert not offload_check.passed


def test_live_probe_rejects_malformed_numeric_evidence_without_crashing(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        "[profiles.offline-workstation]\n"
        'measured_gpu_layers = "malformed"\n'
        'measured_cpu_offload = "malformed"\n',
        encoding="utf-8",
    )

    report = doctor_strict_offline(tmp_path)

    offload = next(check for check in report.checks if check.name == "gpu_layers_zero_cpu_offload")
    assert not offload.passed
    assert report.exit_code == 40


def test_codespace_doctor_classifies_local_model_as_unsupported(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        "[profiles.github-codespace-4c]\n"
        'local_model_policy = "supported"\n'
        'provider_context = "32k"\n'
        "local_model_benchmark = true\n",
        encoding="utf-8",
    )

    report = doctor_codespace(tmp_path, resource_probe=MockCodespaceResourceProbe())
    provider = next(check for check in report.checks if check.name == "optional_provider_policy")

    assert not provider.passed
    assert report.exit_code == 40


def test_codespace_doctor_rejects_loosened_profile_ceilings(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        "[profiles.github-codespace-4c]\n"
        "workers = 8\n"
        "warn_rss_mib = 12288\n"
        "max_rss_mib = 16384\n"
        'default_context = "32k"\n'
        'maximum_context = "32k"\n'
        "requires_model = true\n",
        encoding="utf-8",
    )

    report = doctor_codespace(tmp_path, resource_probe=MockCodespaceResourceProbe())

    for check_name in (
        "codespace_worker_cap",
        "peak_rss_policy",
        "codespace_context_policy",
        "safety_without_optional_capabilities",
    ):
        assert not next(check for check in report.checks if check.name == check_name).passed
    assert report.exit_code == 40


def test_doctor_rejects_symlinked_config_parent(tmp_path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config.toml").write_text("[profiles.codespace]\nworkers = 4\n", encoding="utf-8")
    (tmp_path / ".codex").symlink_to(outside, target_is_directory=True)

    report = doctor_codespace(tmp_path)
    config_check = next(
        check for check in report.checks if check.name == "config_syntax_and_profile"
    )
    assert not config_check.passed
    assert "symlinked" in config_check.detail


def test_doctor_rejects_malformed_profiles_without_crashing(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text("profiles = []\n", encoding="utf-8")

    assert doctor_codespace(tmp_path).exit_code == 40
    assert (
        doctor_strict_offline(
            tmp_path,
            hardware_probe=MockHardwareProbe(),
        ).exit_code
        == 40
    )
