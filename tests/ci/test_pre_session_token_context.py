from __future__ import annotations

from scripts.ci import pre_session_context
from scripts.ci._token_resolver import CredentialResolution, TokenResolutionError


def test_pre_session_token_uses_authenticated_canonical_resolution(monkeypatch):
    seen: list[str] = []
    credential = CredentialResolution(
        token="selected-token",
        source="CODEX_BACKUP_KEY",
        operation="read",
        scopes=("repo",),
    )

    def resolve(operation: str):
        seen.append(operation)
        return credential

    monkeypatch.setattr(pre_session_context, "resolve_credential", resolve)

    assert pre_session_context._token() == "selected-token"
    assert seen == ["read"]


def test_pre_session_token_fails_closed_when_all_candidates_are_invalid(monkeypatch):
    def reject(_operation: str):
        raise TokenResolutionError("rejected")

    monkeypatch.setattr(pre_session_context, "resolve_credential", reject)

    assert pre_session_context._token() == ""
