"""Focused tests for the sanitized local MCP health probe."""

from __future__ import annotations

import urllib.error

from scripts.ci import mcp_health


def test_rejects_unapproved_origin() -> None:
    report = mcp_health.probe("https://example.com")

    assert report["server_observed"] is False
    assert "configuration" in report["error"]
    assert report["exit_code"] == 3


def test_transport_unavailable_is_sanitized(monkeypatch) -> None:
    def unavailable(*args, **kwargs):
        raise urllib.error.URLError("secret-free unavailable")

    monkeypatch.setattr(mcp_health.urllib.request, "urlopen", unavailable)

    report = mcp_health.probe("http://127.0.0.1:8765")

    assert report["server_observed"] is False
    assert report["error"] == "transport: URLError"
    assert report["exit_code"] == 3
