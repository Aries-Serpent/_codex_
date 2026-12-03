"""Security regressions for the Copilot Agents secret and variable writer."""

from __future__ import annotations

import json
import types
from typing import Any

import pytest

from scripts.ci import agents_secret_writer as writer


def test_dry_run_never_resolves_or_calls_api(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(
        writer,
        "resolve_credential",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("resolved credential")),
    )
    monkeypatch.setattr(
        writer,
        "api_request",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("called API")),
    )

    result = writer.main(
        [
            "--kind",
            "secret",
            "--action",
            "set",
            "--name",
            "COPILOT_MCP_TEST",
            "--value-env",
            "TEST_SECRET",
            "--dry-run",
            "--json",
        ]
    )

    assert result == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "dry_run": True,
        "scope": "repo",
        "kind": "secret",
        "action": "set",
        "name": "COPILOT_MCP_TEST",
    }


def test_api_request_uses_bearer_authorization(monkeypatch: pytest.MonkeyPatch) -> None:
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

    monkeypatch.setattr(writer.urllib.request, "urlopen", urlopen)

    token = "unit-test-" + "token"
    assert writer.api_request(token, "GET", "/repos/owner/repo") == (200, {})
    assert captured[0].get_header("Authorization") == "Bearer " + token


def test_secret_set_uses_encryption_and_never_prints_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> None:
    secret_canary = "ghu_secret-value-canary"
    monkeypatch.setenv("TEST_SECRET", secret_canary)
    monkeypatch.setattr(
        writer,
        "resolve_credential",
        lambda *_args, **_kwargs: types.SimpleNamespace(token="redacted-token"),
    )

    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def api_request(
        token: str, method: str, path: str, body: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        assert token == "redacted-token"
        calls.append((method, path, body))
        if path.endswith("/public-key"):
            return 200, {"key": "public-key", "key_id": "key-id"}
        return 204, {"status": "updated", "encrypted_value": "must-not-leak"}

    monkeypatch.setattr(writer, "api_request", api_request)
    monkeypatch.setattr(
        writer,
        "encrypt_secret",
        lambda value, public_key, key_id: {
            "encrypted_value": f"encrypted:{len(value)}",
            "key_id": key_id,
        },
    )

    result = writer.main(
        [
            "--kind",
            "secret",
            "--action",
            "set",
            "--name",
            "COPILOT_MCP_TEST",
            "--value-env",
            "TEST_SECRET",
            "--json",
        ]
    )

    assert result == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["ok"] is True
    assert secret_canary not in output
    assert "redacted-token" not in output
    assert calls[0][0] == "GET"
    assert calls[1][0] == "PUT"
    assert calls[1][2] is not None
    assert calls[1][2]["encrypted_value"] == "encrypted:23"


def test_variable_secret_value_is_refused(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("TEST_SECRET", "ghp_variable-canary")
    monkeypatch.setattr(
        writer,
        "resolve_credential",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("resolved credential")),
    )

    result = writer.main(
        [
            "--kind",
            "variable",
            "--action",
            "set",
            "--name",
            "TEST_VARIABLE",
            "--value-env",
            "TEST_SECRET",
            "--json",
        ]
    )

    assert result == 1
    output = capsys.readouterr().out
    assert "secret-like variable value refused" in output
    assert "ghp_variable-canary" not in output


def test_redact_payload_removes_secret_fields() -> None:
    payload = {
        "name": "COPILOT_MCP_TEST",
        "value": "must-not-leak",
        "encrypted_value": "ciphertext",
        "nested": {"token": "token-canary", "updated_at": "2026-12-03T00:00:00Z"},
    }

    redacted = writer.redact_payload(payload)

    assert redacted == {
        "name": "COPILOT_MCP_TEST",
        "nested": {"updated_at": "2026-12-03T00:00:00Z"},
    }


def test_secret_kind_rejects_value_argument(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(
        writer,
        "resolve_credential",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("resolved credential")),
    )

    result = writer.main(
        [
            "--kind",
            "secret",
            "--action",
            "set",
            "--name",
            "COPILOT_MCP_TEST",
            "--value",
            "plaintext-canary",
            "--json",
        ]
    )

    output = capsys.readouterr().out
    assert result == 1
    assert "--value is not allowed" in output
    assert "plaintext-canary" not in output


def test_secret_set_requires_value_env(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(
        writer,
        "resolve_credential",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("resolved credential")),
    )

    result = writer.main(
        [
            "--kind",
            "secret",
            "--action",
            "set",
            "--name",
            "COPILOT_MCP_TEST",
            "--json",
        ]
    )

    assert result == 1
    assert "--value-env is required" in capsys.readouterr().out
