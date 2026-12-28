"""Dual-mode provider and exact token-budget tests."""

from __future__ import annotations

import pytest

from codex.autonomy.provider import (
    GenerationRequest,
    LlamaCppGenerationProvider,
    MockGenerationProvider,
    ProfileProvider,
    TOKEN_BUDGETS,
)


@pytest.mark.parametrize(
    ("name", "total"),
    (("16k", 16000), ("32k", 32000), ("64k", 64000)),
)
def test_exact_token_budget_totals(name: str, total: int) -> None:
    budget = TOKEN_BUDGETS[name]
    assert budget.total == total
    assert sum(slot.tokens for slot in budget.slots) == total


def test_external_llama_endpoint_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="loopback"):
        LlamaCppGenerationProvider("http://example.com/v1")


def test_loopback_llama_endpoint_is_accepted() -> None:
    provider = LlamaCppGenerationProvider("http://127.0.0.1:8080/v1")
    assert provider.provider_name == "llama-cpp-loopback"


def test_mock_and_profile_provider_are_deterministic(tmp_path) -> None:
    mock = MockGenerationProvider('{"diff":"candidate"}')
    response = mock.complete(GenerationRequest(prompt="hello"))
    assert response.content == '{"diff":"candidate"}'

    profile = ProfileProvider(profile="codespace", repo_root=tmp_path, mock=True)
    assert profile.health_check()
    assert profile.complete(
        GenerationRequest(prompt="hello", max_tokens=3000)
    ).provider == "mock"


def test_codespace_provider_requires_configured_endpoint(tmp_path, monkeypatch) -> None:
    from codex.autonomy.provider import CodespaceGenerationProvider

    monkeypatch.delenv("CODEX_CLOUD_LLM_ENDPOINT", raising=False)
    monkeypatch.delenv("COPILOT_CLOUD_LLM_ENDPOINT", raising=False)
    provider = CodespaceGenerationProvider(endpoint=None)
    assert not provider.health_check()
    with pytest.raises(RuntimeError, match="endpoint"):
        provider.complete(GenerationRequest(prompt="hello", max_tokens=3000))


def test_offline_profile_rejects_missing_model_pin(tmp_path) -> None:
    profile = ProfileProvider(
        profile="offline-workstation",
        repo_root=tmp_path,
        mock=False,
    )
    with pytest.raises(RuntimeError, match="model pin"):
        profile.complete(
            GenerationRequest(prompt="hello", max_tokens=3000)
        )
