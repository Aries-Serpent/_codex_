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
                    "github": {"type": "http", "url": "https://example.invalid/mcp/"},
                    "codex-cognitive-brain": {"type": "stdio", "command": "python"},
                    "playwright": {"type": "stdio", "command": "python"},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(codespace_runtime_setup, "ROOT", root)

    report = codespace_runtime_setup.mcp_config_report()

    assert report["ok"] is True
    assert report["missing"] == []


def test_decode_mcp_json_handles_sse() -> None:
    payload = codespace_runtime_setup.decode_mcp_json(
        b'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
    )

    assert payload == {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}


def test_keepalive_report_accepts_12_hour_defaults(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("CODEX_KEEPALIVE_ACTIVE_WINDOW_SECONDS", "43200")
    monkeypatch.setenv("CODEX_KEEPALIVE_MAX_DURATION_SECONDS", "43200")
    monkeypatch.setenv("CODEX_RUNTIME_DIR", str(tmp_path))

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


def test_playwright_report_resolves_npx_and_chromium() -> None:
    report = codespace_runtime_setup.playwright_report()

    assert report["ok"] is True
    assert report["npx"] is not None
    assert report["chromium"] is not None


def test_apply_platform_limits_reports_policy_cap(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACE_NAME", "test-codespace")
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
