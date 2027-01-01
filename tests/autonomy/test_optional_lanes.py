"""Focused tests for explicit Codespace capability lanes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from codex.autonomy import optional_setup, ui_service


def test_optional_setup_requires_measured_disk_headroom(monkeypatch, tmp_path: Path) -> None:
    class UnknownProbe:
        def __init__(self, _root: Path) -> None:
            pass

        def probe(self) -> SimpleNamespace:
            return SimpleNamespace(disk_free_bytes=None)

    monkeypatch.setattr(optional_setup, "LiveCodespaceResourceProbe", UnknownProbe)

    with pytest.raises(optional_setup.OptionalSetupError, match="unavailable"):
        optional_setup.setup_lane(tmp_path, "ui")


def test_optional_setup_rejects_directory_quota(tmp_path: Path) -> None:
    output = tmp_path / "node_modules"
    output.mkdir()
    (output / "large.bin").write_bytes(b"x" * 32)

    with pytest.raises(optional_setup.OptionalSetupError, match="exceeds"):
        optional_setup._enforce_directory_limit(output, 16, "node_modules")


def test_optional_setup_environment_removes_credentials(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "fixture-token")
    monkeypatch.setenv("NPM_TOKEN", "fixture-token")

    environment = optional_setup._safe_environment()

    assert "GITHUB_TOKEN" not in environment
    assert "NPM_TOKEN" not in environment
    assert environment["UV_CONCURRENT_BUILDS"] == "1"
    assert environment["NODE_OPTIONS"] == "--max-old-space-size=512"


def test_ui_probe_rejects_external_url_and_accepts_loopback(monkeypatch) -> None:
    class Response:
        status = 200

    class Connection:
        calls: list[tuple[str, str, int]] = []

        def __init__(self, host: str, port: int, timeout: int):
            self.calls.append((host, port, timeout))

        def request(self, method: str, path: str, headers: dict[str, str]):
            self.calls.append((method, path, 0))

        def getresponse(self):
            return Response()

        def close(self):
            return None

    monkeypatch.setattr(ui_service.http.client, "HTTPConnection", Connection)

    assert ui_service._probe("http://example.com/health") is False
    assert Connection.calls == []
    assert ui_service._probe("http://127.0.0.1:8765/api/health") is True
    assert ("127.0.0.1", 8765, 2) in Connection.calls


def test_ui_stop_does_not_terminate_unrelated_pid(monkeypatch, tmp_path: Path) -> None:
    metadata = tmp_path / "service.owner.json"
    metadata.write_text(
        '{"pid": 4242, "cwd": "/outside", "marker": "npm run dev"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(ui_service, "_metadata_path", lambda _name: metadata)
    monkeypatch.setattr(ui_service, "_owned", lambda *_args: False)
    monkeypatch.setattr(
        ui_service.os,
        "kill",
        lambda *_args: (_ for _ in ()).throw(AssertionError("unrelated PID must survive")),
    )

    result = ui_service.stop_service("cognitive_app")

    assert result == {"stopped": False, "reason": "not_owned"}
    assert not metadata.exists()


def test_ui_start_binds_api_and_frontend_to_loopback(monkeypatch, tmp_path: Path) -> None:
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    commands: list[tuple[str, list[str], Path, str]] = []
    monkeypatch.setattr(ui_service.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "npm" else None)
    monkeypatch.setattr(
        ui_service,
        "ui_services_status",
        lambda _root: {
            "api": {"running": False},
            "ui": {"running": False},
            "bind_host": ui_service.BIND_HOST,
        },
    )

    def fake_start(*, name: str, command: list[str], cwd: Path, marker: str) -> SimpleNamespace:
        commands.append((name, command, cwd, marker))
        return SimpleNamespace()

    monkeypatch.setattr(ui_service, "_start_process", fake_start)
    monkeypatch.setattr(ui_service, "_wait_until_ready", lambda *_args: True)

    report = ui_service.start_ui_services(tmp_path)

    assert report["bind_host"] == "127.0.0.1"
    assert len(commands) == 2
    assert all(ui_service.BIND_HOST in command for _, command, _, _ in commands)
