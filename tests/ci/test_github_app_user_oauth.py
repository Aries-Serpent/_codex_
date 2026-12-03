"""Redaction and file-mode regressions for GitHub App user OAuth."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest

from scripts.ci import github_app_user_oauth as oauth


def test_refresh_user_token_rotates_refresh_token_without_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = tmp_path / "oauth"
    runtime.mkdir()
    oauth.write_mode_600(
        runtime / "user-tokens.json",
        {
            "access_token": "ghu_old-canary",
            "refresh_token": "ghr_old-canary",
        },
    )
    monkeypatch.setattr(oauth, "runtime_dir", lambda: runtime)
    monkeypatch.setattr(oauth, "resolve_client_id", lambda: "Iv1.clientid")
    monkeypatch.setattr(oauth, "resolve_client_secret", lambda: "")

    def api_json(
        method: str,
        url: str,
        token: str = "",
        body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        assert body is not None
        assert body["grant_type"] == "refresh_token"
        assert body["refresh_token"] == "ghr_old-canary"
        return 200, {
            "access_token": "ghu_new-canary",
            "refresh_token": "ghr_new-canary",
            "expires_in": 28800,
        }

    monkeypatch.setattr(oauth, "api_json", api_json)

    report = oauth.refresh_user_token(sync_codespaces=False)
    output = json.dumps(report, sort_keys=True)

    assert report["ok"] is True
    assert "ghu_new-canary" not in output
    assert "ghr_new-canary" not in output

    tokens = oauth.read_mode_600(runtime / "user-tokens.json")
    assert tokens["access_token"] == "ghu_new-canary"
    assert tokens["refresh_token"] == "ghr_new-canary"


def test_status_report_never_prints_secret_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_APP_CLIENT_SECRET", "client-secret-canary")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "-----BEGIN PRIVATE KEY-----private-key-canary")
    monkeypatch.setattr(oauth, "get_app_metadata", lambda: {})

    report = oauth.status_report()
    output = json.dumps(report, sort_keys=True)

    assert report["client_secret"] is True
    assert report["private_key"] is True
    assert "client-secret-canary" not in output
    assert "private-key-canary" not in output


def test_status_report_falls_back_to_codespaces_refresh_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(oauth, "runtime_dir", lambda: tmp_path)
    monkeypatch.setenv("GITHUB_APP_USER_REFRESH_TOKEN", "ghr_codespaces-canary")
    monkeypatch.setattr(oauth, "get_app_metadata", lambda: {})

    report = oauth.status_report()

    assert report["refresh_token_present"] is True
    assert report["refresh_token_source"] == "codespaces_secret"


def test_refresh_user_token_falls_back_to_codespaces_refresh_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = tmp_path / "oauth"
    runtime.mkdir()
    monkeypatch.setattr(oauth, "runtime_dir", lambda: runtime)
    monkeypatch.setenv("GITHUB_APP_USER_REFRESH_TOKEN", "ghr_codespaces-canary")
    monkeypatch.setattr(oauth, "resolve_client_id", lambda: "Iv1.clientid")
    monkeypatch.setattr(oauth, "resolve_client_secret", lambda: "")

    def api_json(
        method: str,
        url: str,
        token: str = "",
        body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        assert body is not None
        assert body["refresh_token"] == "ghr_codespaces-canary"
        return 200, {"access_token": "ghu_new-canary", "expires_in": 28800}

    monkeypatch.setattr(oauth, "api_json", api_json)

    report = oauth.refresh_user_token(sync_codespaces=False)

    assert report["ok"] is True


def test_api_json_uses_bearer_authorization(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[Any] = []

    class Response:
        status = 200

        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def urlopen(request: Any, timeout: int) -> Response:
        assert timeout == 20
        captured.append(request)
        return Response()

    monkeypatch.setattr(oauth.urllib.request, "urlopen", urlopen)

    token = "unit-test-" + "token"
    assert oauth.api_json("GET", "https://api.github.com/app", token) == (200, {})
    assert captured[0].get_header("Authorization") == "Bearer " + token


def test_device_start_returns_code_without_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = tmp_path / "oauth"
    monkeypatch.setattr(oauth, "runtime_dir", lambda: runtime)
    monkeypatch.setattr(oauth, "resolve_client_id", lambda: "Iv1.clientid")

    def api_json(
        method: str, url: str, token: str = "", body: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any]]:
        assert method == "POST"
        assert "client_id" in (body or {})
        return 200, {
            "device_code": "device-code-canary",
            "user_code": "ABCD-EFGH",
            "verification_uri": "https://github.com/login/device",
            "expires_in": 900,
            "interval": 5,
        }

    monkeypatch.setattr(oauth, "api_json", api_json)

    report = oauth.device_start()
    output = json.dumps(report, sort_keys=True)

    assert report["ok"] is True
    assert report["user_code"] == "ABCD-EFGH"
    assert "device-code-canary" not in output

    state = oauth.read_mode_600(runtime / "device-state.json")
    assert state["device_code"] == "device-code-canary"
    mode = stat.S_IMODE((runtime / "device-state.json").stat().st_mode)
    assert mode == 0o600


def test_device_poll_stores_tokens_mode_600_without_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = tmp_path / "oauth"
    runtime.mkdir()
    oauth.write_mode_600(
        runtime / "device-state.json",
        {"device_code": "device-code-canary", "expires_at_epoch": 4102444800, "interval": 5},
    )
    monkeypatch.setattr(oauth, "runtime_dir", lambda: runtime)
    monkeypatch.setattr(oauth, "resolve_client_id", lambda: "Iv1.clientid")
    monkeypatch.setattr(oauth, "resolve_client_secret", lambda: "")

    def api_json(
        method: str, url: str, token: str = "", body: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any]]:
        assert "device-code-canary" in (body or {}).get("device_code", "")
        return 200, {
            "access_token": "ghu_access-canary",
            "refresh_token": "ghr_refresh-canary",
            "expires_in": 28800,
        }

    monkeypatch.setattr(oauth, "api_json", api_json)

    report = oauth.device_poll(sync_codespaces=False)
    output = json.dumps(report, sort_keys=True)

    assert report["ok"] is True
    assert "ghu_access-canary" not in output
    assert "ghr_refresh-canary" not in output

    tokens = oauth.read_mode_600(runtime / "user-tokens.json")
    assert tokens["access_token"] == "ghu_access-canary"
    assert tokens["refresh_token"] == "ghr_refresh-canary"
    mode = stat.S_IMODE((runtime / "user-tokens.json").stat().st_mode)
    assert mode == 0o600


def test_runtime_directory_chmod_failure_is_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(oauth.Path, "home", lambda: tmp_path)

    def denied_chmod(_path: Any, _mode: int) -> None:
        raise PermissionError("chmod denied")

    monkeypatch.setattr(oauth.Path, "chmod", denied_chmod)

    with pytest.raises(RuntimeError, match="secure OAuth runtime"):
        oauth.runtime_dir()


def test_write_replace_failure_returns_no_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(oauth.os, "replace", lambda *_args: (_ for _ in ()).throw(
        PermissionError("replace denied")
    ))
    runtime = tmp_path / "oauth"

    with pytest.raises(RuntimeError, match="oauth_secure_write_failed"):
        oauth.write_mode_600(runtime / "user-tokens.json", {"access_token": "ghu_canary"})

    assert not (runtime / "user-tokens.json").exists()
