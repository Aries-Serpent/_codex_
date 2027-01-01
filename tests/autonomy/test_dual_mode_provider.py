"""Dual-mode provider and exact token-budget tests."""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from codex.autonomy.control_plane import GovernanceControlPlane
from codex.autonomy.provider import (
    TOKEN_BUDGETS,
    GenerationRequest,
    LlamaCppGenerationProvider,
    MockGenerationProvider,
    ProfileProvider,
)


@pytest.mark.parametrize(
    ("name", "total"),
    (("8k", 8000), ("16k", 16000), ("32k", 32000), ("64k", 64000)),
)
def test_exact_token_budget_totals(name: str, total: int) -> None:
    budget = TOKEN_BUDGETS[name]
    assert budget.total == total
    assert sum(slot.tokens for slot in budget.slots) == total


def test_codespace_provider_defaults_to_8k_context(tmp_path) -> None:
    request = GenerationRequest(prompt="bounded prompt")
    provider = ProfileProvider(profile="github-codespace-4c", repo_root=tmp_path, mock=True)

    assert request.budget_name == "8k"
    assert provider.context == "8k"


def test_offline_loopback_response_is_bounded() -> None:
    class OversizedResponse:
        def read(self, size: int) -> bytes:
            assert size == 4 * 1024 * 1024 + 1
            return b"x" * (4 * 1024 * 1024 + 1)

    from codex.autonomy.provider import _read_bounded_response

    with pytest.raises(RuntimeError, match="exceeded 4 MiB"):
        _read_bounded_response(OversizedResponse())


def test_loopback_http_error_with_structured_choices_is_rejected(tmp_path) -> None:
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock model")

    class ErrorHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            body = json.dumps({"choices": [{"message": {"content": "fake success"}}]}).encode()
            self.send_response(500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), ErrorHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = LlamaCppGenerationProvider(
            f"http://127.0.0.1:{server.server_port}/v1",
            model_path=model,
            model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
        )
        with pytest.raises(RuntimeError, match="HTTP 500"):
            provider.complete(GenerationRequest(prompt="hello", max_tokens=100))
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_unix_loopback_connection_closes_on_oversized_response(tmp_path, monkeypatch) -> None:
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock model")
    connection_closed: dict[str, bool] = {"closed": False}

    class OversizedResponse:
        status = 200

        def read(self, size: int) -> bytes:
            assert size == 4 * 1024 * 1024 + 1
            return b"x" * (4 * 1024 * 1024 + 1)

    class FakeUnixConnection:
        timeout = 120

        def request(self, *_args, **_kwargs) -> None:
            return None

        def getresponse(self) -> OversizedResponse:
            return OversizedResponse()

        def close(self) -> None:
            connection_closed["closed"] = True

    monkeypatch.setattr(
        "codex.autonomy.provider.UnixSocketHTTPConnection",
        lambda _socket: FakeUnixConnection(),
    )
    runtime_dir = tmp_path / ".codex" / "runtime"
    runtime_dir.mkdir(parents=True)
    provider = LlamaCppGenerationProvider(
        "http://127.0.0.1:8080/v1",
        unix_socket=str(runtime_dir / "llama.sock"),
        socket_root=tmp_path,
        model_path=model,
        model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
    )

    with pytest.raises(RuntimeError, match="exceeded 4 MiB"):
        provider._post({"prompt": "fixture"})

    assert connection_closed["closed"] is True


def test_external_llama_endpoint_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="loopback"):
        LlamaCppGenerationProvider("http://example.com/v1")


def test_open_no_redirect_disables_ambient_proxies(monkeypatch) -> None:
    from codex.autonomy.provider import _open_no_redirect

    observed: dict[str, object] = {}

    class FakeOpener:
        def open(self, _request, timeout):
            observed["timeout"] = timeout
            return "response"

    def build_opener(*handlers):
        observed["handlers"] = handlers
        return FakeOpener()

    monkeypatch.setattr("codex.autonomy.provider.urllib.request.build_opener", build_opener)
    request = urllib.request.Request("http://127.0.0.1:8080/v1")

    assert _open_no_redirect(request, timeout=3) == "response"
    assert any(
        isinstance(handler, urllib.request.ProxyHandler) and handler.proxies == {}
        for handler in observed["handlers"]
    )
    assert observed["timeout"] == 3


def test_unix_provider_rejects_non_mapping_json(tmp_path, monkeypatch) -> None:
    runtime_dir = tmp_path / ".codex" / "runtime"
    runtime_dir.mkdir(parents=True)

    class ListResponse:
        status = 200

        def read(self, _size: int) -> bytes:
            return b"[]"

    class FakeUnixConnection:
        timeout = 120

        def request(self, *_args, **_kwargs) -> None:
            return None

        def getresponse(self) -> ListResponse:
            return ListResponse()

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        "codex.autonomy.provider.UnixSocketHTTPConnection",
        lambda _socket: FakeUnixConnection(),
    )
    provider = LlamaCppGenerationProvider(
        "http://127.0.0.1:8080/v1",
        unix_socket=str(runtime_dir / "llama.sock"),
        socket_root=tmp_path,
    )

    with pytest.raises(RuntimeError, match="invalid structured response"):
        provider._post({"prompt": "fixture"})


def test_loopback_llama_endpoint_is_accepted() -> None:
    provider = LlamaCppGenerationProvider("http://127.0.0.1:8080/v1")
    assert provider.provider_name == "llama-cpp-loopback"


def test_mock_and_profile_provider_are_deterministic(tmp_path) -> None:
    mock = MockGenerationProvider('{"diff":"candidate"}')
    response = mock.complete(GenerationRequest(prompt="hello"))
    assert response.content == '{"diff":"candidate"}'

    profile = ProfileProvider(profile="codespace", repo_root=tmp_path, mock=True)
    assert profile.health_check()
    assert (
        profile.complete(
            GenerationRequest(prompt="hello", max_tokens=3000, budget_name="16k")
        ).provider
        == "mock"
    )


def test_codespace_provider_rejects_file_endpoint() -> None:
    from codex.autonomy.provider import CodespaceGenerationProvider

    with pytest.raises(RuntimeError, match="HTTP"):
        CodespaceGenerationProvider(endpoint="file:///etc/passwd")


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
        profile.complete(GenerationRequest(prompt="hello", max_tokens=3000, budget_name="16k"))


def test_offline_model_pin_rejects_symlink(tmp_path) -> None:
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock model")
    link = tmp_path / "linked.gguf"
    link.symlink_to(model)
    provider = LlamaCppGenerationProvider(
        "http://127.0.0.1:8080/v1",
        model_path=link,
        model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
    )
    with pytest.raises(RuntimeError, match="symlink"):
        provider._verify_model_pin()


def test_model_circuit_recovers_after_cooldown(tmp_path) -> None:
    now = [100.0]
    plane = GovernanceControlPlane(tmp_path)
    plane.model_circuit._clock = lambda: now[0]
    for _ in range(plane.model_circuit.failure_threshold):
        plane.model_circuit.record_failure()
    provider = ProfileProvider(
        profile="codespace",
        repo_root=tmp_path,
        mock=True,
        control_plane=plane,
    )

    with pytest.raises(RuntimeError, match="open"):
        provider.complete(GenerationRequest(prompt="hello", max_tokens=100))
    now[0] += plane.model_circuit.recovery_seconds + 1
    response = provider.complete(GenerationRequest(prompt="hello", max_tokens=100))
    assert response.provider == "mock"


def test_codespace_config_cannot_enable_implicit_mock(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text(
        '[profiles.codespace]\nllm_endpoint = ""\nmock_by_default = true\n',
        encoding="utf-8",
    )

    profile = ProfileProvider(profile="codespace", repo_root=tmp_path, mock=False)
    assert not profile.health_check()
    with pytest.raises(RuntimeError, match="endpoint"):
        profile.complete(GenerationRequest(prompt="hello", max_tokens=100))


def test_generation_request_default_response_budget_is_supported() -> None:
    request = GenerationRequest(prompt="hello")
    assert request.max_tokens == 1200
    budget = TOKEN_BUDGETS[request.budget_name]
    assert request.max_tokens <= budget.slot("response").tokens


def test_profile_rejects_unknown_budget(tmp_path) -> None:
    profile = ProfileProvider(profile="codespace", repo_root=tmp_path, mock=True)
    with pytest.raises(ValueError, match="unknown token budget"):
        profile.complete(
            GenerationRequest(
                prompt="hello",
                max_tokens=100,
                budget_name="unknown",
            )
        )


def test_profile_rejects_malformed_profile_table_fail_closed(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text("profiles = []\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="profiles"):
        ProfileProvider(profile="codespace", repo_root=tmp_path, mock=False)


def test_profile_rejects_non_table_named_profile(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text("[profiles]\ncodespace = []\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="profiles.codespace"):
        ProfileProvider(profile="codespace", repo_root=tmp_path, mock=False)


def test_profile_rejects_symlinked_config_component(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    outside = tmp_path / "outside.toml"
    outside.write_text('[profiles.codespace]\nllm_endpoint = "https://example.invalid/v1"\n')
    (codex_dir / "config.toml").symlink_to(outside)

    with pytest.raises(RuntimeError, match="symlink"):
        ProfileProvider(profile="codespace", repo_root=tmp_path, mock=False)


def test_profile_rejects_symlinked_codex_directory(tmp_path) -> None:
    outside = tmp_path / "outside-codex"
    outside.mkdir()
    (outside / "config.toml").write_text(
        '[profiles.codespace]\nllm_endpoint = "https://example.invalid/v1"\n'
    )
    (tmp_path / ".codex").symlink_to(outside, target_is_directory=True)

    with pytest.raises(RuntimeError, match="symlink"):
        ProfileProvider(profile="codespace", repo_root=tmp_path, mock=False)


def test_profile_rejects_malformed_toml_config(tmp_path) -> None:
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text("[profiles.codespace\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="malformed TOML"):
        ProfileProvider(profile="codespace", repo_root=tmp_path, mock=False)


def test_offline_provider_rejects_resolved_external_localhost(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "codex.autonomy.provider.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(2, 1, 6, "", ("93.184.216.34", 80))],
    )

    with pytest.raises(RuntimeError, match="loopback"):
        LlamaCppGenerationProvider("http://localhost:8080/v1")


def test_loopback_resolution_change_is_rejected(monkeypatch) -> None:
    loopback = [(2, 1, 6, "", ("127.0.0.1", 8080))]
    monkeypatch.setattr(
        "codex.autonomy.provider.socket.getaddrinfo", lambda *_args, **_kwargs: loopback
    )
    provider = LlamaCppGenerationProvider("http://localhost:8080/v1")

    external = [(2, 1, 6, "", ("93.184.216.34", 8080))]
    monkeypatch.setattr(
        "codex.autonomy.provider.socket.getaddrinfo", lambda *_args, **_kwargs: external
    )
    with pytest.raises(RuntimeError, match="resolution changed"):
        provider._ensure_loopback_resolution()


def test_loopback_http_url_is_pinned_to_numeric_address(monkeypatch) -> None:
    loopback = [(2, 1, 6, "", ("127.0.0.1", 8080))]
    monkeypatch.setattr(
        "codex.autonomy.provider.socket.getaddrinfo", lambda *_args, **_kwargs: loopback
    )
    provider = LlamaCppGenerationProvider("http://localhost:8080/v1")

    pinned, host_header = provider._pinned_http_url("http://localhost:8080/v1/chat/completions")

    assert pinned == "http://127.0.0.1:8080/v1/chat/completions"
    assert host_header == "localhost:8080"


def test_unix_socket_outside_runtime_is_rejected(tmp_path) -> None:
    from codex.autonomy.provider import _validate_unix_socket_path

    outside = tmp_path / "docker.sock"
    with pytest.raises(RuntimeError, match="approved runtime directory"):
        _validate_unix_socket_path(outside, tmp_path)


def test_unix_socket_symlink_component_is_rejected(tmp_path) -> None:
    from codex.autonomy.provider import _validate_unix_socket_path

    runtime = tmp_path / ".codex" / "runtime"
    runtime.mkdir(parents=True)
    outside = tmp_path / "outside.sock"
    outside.symlink_to(outside)
    socket = runtime / "llama.sock"
    socket.symlink_to(outside)

    with pytest.raises(RuntimeError, match="symlinks"):
        _validate_unix_socket_path(socket, tmp_path)


def test_unix_socket_inside_runtime_is_allowed(tmp_path) -> None:
    from codex.autonomy.provider import _validate_unix_socket_path

    runtime = tmp_path / ".codex" / "runtime" / "llama.sock"
    runtime.parent.mkdir(parents=True)
    assert _validate_unix_socket_path(runtime, tmp_path) == runtime


def test_loopback_endpoint_helper_rejects_external_resolution(monkeypatch) -> None:
    from codex.autonomy.provider import _is_loopback_http_endpoint

    monkeypatch.setattr(
        "codex.autonomy.provider.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(2, 1, 6, "", ("93.184.216.34", 80))],
    )
    assert not _is_loopback_http_endpoint("http://localhost:8080/v1")


def test_offline_provider_does_not_follow_loopback_redirect(tmp_path) -> None:
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock model")

    class SuccessHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps({"choices": [{"message": {"content": "followed"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            return

    destination = ThreadingHTTPServer(("127.0.0.1", 0), SuccessHandler)
    destination_thread = threading.Thread(target=destination.serve_forever, daemon=True)
    destination_thread.start()

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            destination_url = f"http://127.0.0.1:{destination.server_port}/v1/chat/completions"
            self.send_response(302)
            self.send_header("Location", destination_url)
            self.end_headers()

        def log_message(self, *_: object) -> None:
            return

    source = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    source_thread = threading.Thread(target=source.serve_forever, daemon=True)
    source_thread.start()
    try:
        provider = LlamaCppGenerationProvider(
            f"http://127.0.0.1:{source.server_port}/v1",
            model_path=model,
            model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
        )
        with pytest.raises(RuntimeError, match="HTTP 302"):
            provider.complete(GenerationRequest(prompt="hello", max_tokens=100))
    finally:
        source.shutdown()
        destination.shutdown()
        source_thread.join(timeout=5)
        destination_thread.join(timeout=5)
        source.server_close()
        destination.server_close()
