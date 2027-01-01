"""Focused tests for launch-time Codespace runtime setup."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

from scripts.autonomous import codespace_runtime_setup


def test_mcp_config_requires_github_brain_and_playwright(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "url": "https://api.githubcopilot.com/mcp/",
                        "headers": {"Authorization": "Bearer ${env:CODEX_GITHUB_MCP_TOKEN}"},
                    },
                    "codex-cognitive-brain": {
                        "type": "stdio",
                        "command": "python",
                        "args": ["server.py"],
                    },
                    "playwright": {
                        "type": "stdio",
                        "command": "python",
                        "args": ["launcher.py"],
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is True
    assert report["missing"] == []
    assert report["misconfigured"] == []


def test_mcp_config_rejects_wrong_github_authorization(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "url": "https://api.githubcopilot.com/mcp/",
                        "headers": {"Authorization": "Bearer ${env:GITHUB_TOKEN}"},
                    },
                    "codex-cognitive-brain": {
                        "type": "stdio",
                        "command": "python",
                        "args": ["server.py"],
                    },
                    "playwright": {
                        "type": "stdio",
                        "command": "python",
                        "args": ["launcher.py"],
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert report["misconfigured"] == ["github_authorization"]


def test_mcp_config_rejects_non_object_github_entry(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()

    for invalid_github in (None, "github"):
        (config_dir / "mcp.json").write_text(
            json.dumps(
                {
                    "servers": {
                        "github": invalid_github,
                        "codex-cognitive-brain": {
                            "type": "stdio",
                            "command": "python",
                            "args": ["server.py"],
                        },
                        "playwright": {
                            "type": "stdio",
                            "command": "python",
                            "args": ["launcher.py"],
                        },
                    }
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

        report = codespace_runtime_setup.mcp_config_report()

        assert report["ok"] is False
        assert report["misconfigured"] == ["github_not_object"]


def test_mcp_config_rejects_non_object_root(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert report["error"] == "root_not_object"


def test_mcp_config_rejects_non_object_required_servers(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "url": "https://api.githubcopilot.com/mcp/",
                        "headers": {"Authorization": "Bearer " + "${env:CODEX_GITHUB_MCP_TOKEN}"},
                    },
                    "codex-cognitive-brain": None,
                    "playwright": "broken",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert report["misconfigured"] == [
        "codex-cognitive-brain_not_object",
        "playwright_not_object",
    ]


def test_mcp_config_rejects_missing_transport_fields(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "headers": {"Authorization": "Bearer " + "${env:CODEX_GITHUB_MCP_TOKEN}"},
                    },
                    "codex-cognitive-brain": {"type": "stdio", "args": ["server.py"]},
                    "playwright": {"type": "stdio", "command": "", "args": ["launcher.py"]},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert report["misconfigured"] == [
        "github_url",
        "codex-cognitive-brain_command",
        "playwright_command",
    ]


def test_setup_workflow_reports_unknown_branch_status() -> None:
    workflow = (
        codespace_runtime_setup.ROOT / ".github" / "workflows" / "copilot-setup-steps.yml"
    ).read_text(encoding="utf-8")

    assert "COPILOT_BRANCH_BEHIND=unknown" in workflow
    assert "BEHIND=$(git" in workflow


def test_mcp_config_rejects_https_non_github_origin(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "url": "https://attacker.example/mcp/",
                        "headers": {"Authorization": "Bearer " + "${env:CODEX_GITHUB_MCP_TOKEN}"},
                    },
                    "codex-cognitive-brain": {"type": "stdio", "command": "python"},
                    "playwright": {"type": "stdio", "command": "python"},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert "github_url" in report["misconfigured"]


def test_mcp_config_rejects_http_github_url(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "url": "http://example.invalid/mcp/",
                        "headers": {"Authorization": "Bearer " + "${env:CODEX_GITHUB_MCP_TOKEN}"},
                    },
                    "codex-cognitive-brain": {"type": "stdio", "command": "python"},
                    "playwright": {"type": "stdio", "command": "python"},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert "github_url" in report["misconfigured"]


def test_mcp_config_rejects_invalid_url_args_and_command(monkeypatch, tmp_path) -> None:
    root = tmp_path
    config_dir = root / ".vscode"
    config_dir.mkdir()
    (config_dir / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "type": "http",
                        "url": "not-a-url",
                        "headers": {"Authorization": "Bearer " + "${env:CODEX_GITHUB_MCP_TOKEN}"},
                    },
                    "codex-cognitive-brain": {
                        "type": "stdio",
                        "command": "codex-command-that-does-not-exist",
                        "args": 42,
                    },
                    "playwright": {
                        "type": "stdio",
                        "command": "python",
                        "args": [],
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is False
    assert report["misconfigured"] == [
        "github_url",
        "codex-cognitive-brain_args",
        "codex-cognitive-brain_command",
        "playwright_args",
    ]


def test_decode_mcp_json_handles_sse() -> None:
    payload = codespace_runtime_setup.decode_mcp_json(
        b'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
    )

    assert payload == {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}


def test_probe_http_endpoint_reports_transport_failure(monkeypatch) -> None:
    import urllib.error

    def fail(_url: str, timeout: int) -> None:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(codespace_runtime_setup.urllib.request, "urlopen", fail)

    report = codespace_runtime_setup.probe_http_endpoint("http://127.0.0.1:8765/api/health")

    assert report == {"ok": False, "http_status": None, "error_type": "transport"}


def test_local_services_report_requires_api_ui_keepalive_and_mcp(monkeypatch) -> None:
    monkeypatch.setattr(
        codespace_runtime_setup,
        "probe_http_endpoint",
        lambda url: {"ok": True, "http_status": 200},
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "cognitive_brain_mcp_processes",
        lambda: [{"pid": 1234, "cwd": "/workspaces/_codex_"}],
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "keepalive_report",
        lambda: {"ok": True, "status": {"running": True, "active": True}},
    )

    report = codespace_runtime_setup.local_services_report()

    assert report["ok"] is True
    assert report["cli_api"]["http_status"] == 200
    assert report["cognitive_app"]["http_status"] == 200
    assert report["cognitive_brain_mcp"]["processes"][0]["pid"] == 1234


def test_keepalive_report_accepts_12_hour_defaults(monkeypatch, tmp_path) -> None:
    from scripts.autonomous import codespace_keepalive

    monkeypatch.setenv("CODEX_KEEPALIVE_ACTIVE_WINDOW_SECONDS", "43200")
    monkeypatch.setenv("CODEX_KEEPALIVE_MAX_DURATION_SECONDS", "43200")
    monkeypatch.setenv("CODEX_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(
        codespace_keepalive,
        "read_status",
        lambda *_args: {
            "running": True,
            "active": True,
            "max_duration_seconds": 43200,
        },
    )

    report = codespace_runtime_setup.keepalive_report()

    assert report["ok"] is True
    assert report["configured_active_window_seconds"] == 43200
    assert report["configured_max_duration_seconds"] == 43200


def test_keepalive_report_does_not_trust_stale_snapshot(monkeypatch, tmp_path) -> None:
    from scripts.autonomous import codespace_keepalive

    monkeypatch.setenv("CODEX_KEEPALIVE_ACTIVE_WINDOW_SECONDS", "43200")
    monkeypatch.setenv("CODEX_KEEPALIVE_MAX_DURATION_SECONDS", "43200")
    monkeypatch.setenv("CODEX_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(
        codespace_keepalive,
        "read_status",
        lambda *_args: {"running": False, "active": False, "max_duration_seconds": 43200},
    )

    report = codespace_runtime_setup.keepalive_report()

    assert report["status"]["running"] is False
    assert report["status"]["active"] is False


def test_playwright_report_resolves_npx_and_chromium(monkeypatch, tmp_path) -> None:
    npx = tmp_path / "npx"
    chromium = tmp_path / "chromium"
    npx.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    chromium.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    npx.chmod(0o755)
    chromium.chmod(0o755)

    from scripts.autonomous import launch_playwright_mcp

    monkeypatch.setattr(launch_playwright_mcp, "resolve_npx", lambda: npx)
    monkeypatch.setattr(launch_playwright_mcp, "resolve_chromium", lambda: chromium)

    report = codespace_runtime_setup.playwright_report()

    assert report["ok"] is True
    assert report["npx"] is not None
    assert report["chromium"] is not None


def test_apply_platform_limits_requires_fresh_authority(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACE_NAME", "test-codespace")
    monkeypatch.setattr(
        codespace_runtime_setup,
        "mutation_authority_error",
        lambda **_kwargs: "session_authority_branch_mismatch",
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "run_gh",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("run_gh must not execute")),
    )

    report = codespace_runtime_setup.apply_platform_limits()

    assert report["ok"] is False
    assert report["reason"] == "session_authority_branch_mismatch"


def test_apply_platform_limits_requires_both_platform_fields(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACE_NAME", "test-codespace")
    monkeypatch.setattr(
        codespace_runtime_setup,
        "mutation_authority_error",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "resolve_credential",
        lambda *_args, **_kwargs: SimpleNamespace(source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "run_gh",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(
                {
                    "idle_timeout_minutes": 240,
                    "retention_period_minutes": 43200,
                    "state": "Available",
                }
            ),
            stderr="",
        ),
    )

    report = codespace_runtime_setup.apply_platform_limits()

    assert report["applied"] is True
    assert report["platform_policy_limit"] is False


def test_apply_platform_limits_reports_missing_retention(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACE_NAME", "test-codespace")
    monkeypatch.setattr(
        codespace_runtime_setup,
        "mutation_authority_error",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "resolve_credential",
        lambda *_args, **_kwargs: SimpleNamespace(source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "run_gh",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(
                {
                    "idle_timeout_minutes": 240,
                    "state": "Available",
                }
            ),
            stderr="",
        ),
    )

    report = codespace_runtime_setup.apply_platform_limits()

    assert report["applied"] is False
    assert report["platform_policy_limit"] is True


def test_apply_platform_limits_reports_policy_cap(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACE_NAME", "test-codespace")
    monkeypatch.setattr(
        codespace_runtime_setup,
        "mutation_authority_error",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "resolve_credential",
        lambda *_args, **_kwargs: SimpleNamespace(source="CODEX_MASTER_KEY"),
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "run_gh",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(
                {
                    "idle_timeout_minutes": 30,
                    "retention_period_minutes": 43200,
                    "state": "Available",
                }
            ),
            stderr="",
        ),
    )

    report = codespace_runtime_setup.apply_platform_limits()

    assert report["ok"] is True
    assert report["applied"] is False
    assert report["observed_idle_timeout_minutes"] == 30
    assert report["platform_policy_limit"] is True


def test_lifecycle_hooks_do_not_start_services_or_mutate_platform() -> None:
    scripts_dir = codespace_runtime_setup.ROOT / ".devcontainer" / "scripts"
    hooks = {
        script: (scripts_dir / script).read_text(encoding="utf-8")
        for script in ("post-start.sh", "post-attach.sh")
    }
    forbidden = (
        "codespace_keepalive.py start",
        "codespace_keepalive.py restart",
        "--apply-platform-limits",
        "gh variable set",
        "gh codespace ports visibility",
        "nohup",
        "npm run dev",
    )

    for script, body in hooks.items():
        assert not [token for token in forbidden if token in body], script


def test_ensure_session_does_not_launch_lifecycle_hook(monkeypatch) -> None:
    commands: list[list[str]] = []
    monkeypatch.setattr(
        codespace_runtime_setup,
        "local_services_report",
        lambda: {"ok": False, "optional": True},
    )

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout='{"resumed": true}\n', stderr="")

    monkeypatch.setattr(codespace_runtime_setup.subprocess, "run", fake_run)

    report = codespace_runtime_setup.ensure_session_report()

    assert report["launched_post_start"] is False
    assert report["post_start_exit_code"] is None
    assert report["ok"] is True
    assert commands and all("post-start.sh" not in command for command in commands)


def test_devcontainer_does_not_enable_keepalive() -> None:
    devcontainer = (
        codespace_runtime_setup.ROOT / ".devcontainer" / "devcontainer.json"
    ).read_text(encoding="utf-8")

    assert '"CODEX_KEEPALIVE_ENABLED": "false"' in devcontainer
    assert "CODEX_KEEPALIVE_ACTIVE_WINDOW_SECONDS" not in devcontainer
    assert "CODEX_KEEPALIVE_MAX_DURATION_SECONDS" not in devcontainer


def test_default_runtime_setup_is_safety_only(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        codespace_runtime_setup,
        "safety_doctor_report",
        lambda: {"profile": "github-codespace-4c", "passed": True, "exit_code": 0},
        raising=False,
    )
    monkeypatch.setattr(
        codespace_runtime_setup,
        "build_report",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("optional capability report must not run")
        ),
    )

    assert codespace_runtime_setup.main(["--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["report_type"] == "safety_doctor"
    assert report["passed"] is True
