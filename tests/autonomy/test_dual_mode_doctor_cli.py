"""Profile-aware doctor and unified CLI tests."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from codex.autonomy.cli import doctor_command, init_command
from codex.autonomy.cli import main as unified_main
from codex.autonomy.doctor import (
    HardwareProbeResult,
    doctor_codespace,
    doctor_strict_offline,
)


class MockHardwareProbe:
    def probe(self) -> HardwareProbeResult:
        return HardwareProbeResult(
            peak_vram_gb=12.0,
            gpu_layers=-1,
            cpu_offload=0,
            kv_cache_fit=True,
            nvme_free_gb=200.0,
            ram_free_gb=16.0,
        )


def _write_offline_config(repo: Path, gguf: Path) -> None:
    codex_dir = repo / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(gguf.read_bytes()).hexdigest()
    (codex_dir / "config.toml").write_text(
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
    report = doctor_codespace(tmp_path)
    assert report.exit_code == 0
    assert report.passed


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


def test_init_command_creates_unified_database(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert init_command(["--profile", "offline-workstation", "--json"]) == 0
    config_text = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert 'profile = "offline-workstation"' in config_text
    assert (tmp_path / ".codex" / "codex.sqlite").is_file()


def test_unified_help_returns_success(capsys) -> None:
    assert unified_main(["--help"]) == 0
    assert "{init,doctor,verify,heal,daemon}" in capsys.readouterr().out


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
