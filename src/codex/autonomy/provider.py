"""Profile-aware generation providers and exact context-token budgets."""

from __future__ import annotations

import http.client
import json
import os
import socket
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.12 is required
    tomllib = None  # type: ignore[assignment]


@dataclass(frozen=True, slots=True)
class BudgetSlot:
    """One named, exact token allocation in a context budget."""

    name: str
    tokens: int


@dataclass(frozen=True, slots=True)
class TokenBudget:
    """A mathematically exact named context budget."""

    name: str
    total: int
    slots: tuple[BudgetSlot, ...]

    def __post_init__(object_self) -> None:
        actual = sum(slot.tokens for slot in object_self.slots)
        if actual != object_self.total:
            raise ValueError(
                f"{object_self.name} budget mismatch: slots={actual}, total={object_self.total}"
            )


TOKEN_BUDGETS: dict[str, TokenBudget] = {
    "16k": TokenBudget(
        "16k",
        16_000,
        (
            BudgetSlot("policy", 800),
            BudgetSlot("goal", 600),
            BudgetSlot("plan", 1_200),
            BudgetSlot("ast", 3_500),
            BudgetSlot("episodic", 800),
            BudgetSlot("diff", 2_000),
            BudgetSlot("evidence", 2_500),
            BudgetSlot("response", 3_000),
            BudgetSlot("reserve", 1_600),
        ),
    ),
    "32k": TokenBudget(
        "32k",
        32_000,
        (
            BudgetSlot("policy", 1_500),
            BudgetSlot("goal", 1_000),
            BudgetSlot("plan", 2_000),
            BudgetSlot("ast", 6_000),
            BudgetSlot("episodic", 2_000),
            BudgetSlot("diff", 4_000),
            BudgetSlot("evidence", 4_000),
            BudgetSlot("scratch", 2_500),
            BudgetSlot("response", 6_000),
            BudgetSlot("reserve", 3_000),
        ),
    ),
    "64k": TokenBudget(
        "64k",
        64_000,
        (
            BudgetSlot("policy", 2_000),
            BudgetSlot("goal", 2_000),
            BudgetSlot("plan", 4_000),
            BudgetSlot("ast", 24_000),
            BudgetSlot("episodic", 6_000),
            BudgetSlot("diff", 10_000),
            BudgetSlot("evidence", 10_000),
            BudgetSlot("scratch", 2_000),
            BudgetSlot("response", 2_000),
            BudgetSlot("reserve", 2_000),
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    prompt: str
    system_prompt: str | None = None
    max_tokens: int = 4096
    temperature: float = 0.0
    model: str | None = None
    metadata: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class GenerationResponse:
    content: str
    model: str
    usage: dict[str, int]
    finish_reason: str = "stop"
    provider: str = "unknown"


class GenerationProvider:
    """Sync provider abstraction used by the deterministic autonomous core."""

    @property
    def provider_name(self) -> str:
        raise NotImplementedError

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        raise NotImplementedError

    def health_check(self) -> bool:
        raise NotImplementedError


class MockGenerationProvider(GenerationProvider):
    """Deterministic loopback-compatible provider for offline tests."""

    def __init__(self, response: str | None = None) -> None:
        self.response = response

    @property
    def provider_name(self) -> str:
        return "mock"

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        content = self.response or os.getenv("CODEX_LLM_MOCK_RESPONSE") or '{"diff":""}'
        usage = {
            "prompt_tokens": max(1, len(request.prompt) // 4),
            "completion_tokens": max(1, len(content) // 4),
            "total_tokens": max(2, (len(request.prompt) + len(content)) // 4),
        }
        return GenerationResponse(
            content=content,
            model=request.model or "deterministic-mock",
            usage=usage,
            provider=self.provider_name,
        )

    def health_check(self) -> bool:
        return True


class CodespaceGenerationProvider(GenerationProvider):
    """Configured Codespace/Copilot cloud route or explicit mock fallback."""

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        model: str = "copilot-cloud",
        mock: MockGenerationProvider | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self.endpoint = (
            endpoint
            or os.getenv("CODEX_CLOUD_LLM_ENDPOINT")
            or os.getenv("COPILOT_CLOUD_LLM_ENDPOINT")
        )
        self.model = model or os.getenv("CODEX_CLOUD_MODEL") or "copilot-cloud"
        self.mock = mock
        self.timeout_seconds = timeout_seconds

    @property
    def provider_name(self) -> str:
        return "codespace-cloud"

    def health_check(self) -> bool:
        return self.mock is not None or bool(self.endpoint)

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        if self.mock is not None:
            return self.mock.complete(request)
        if not self.endpoint:
            return MockGenerationProvider().complete(request)
        payload = {
            "model": request.model or self.model,
            "messages": [
                *(
                    [{"role": "system", "content": request.system_prompt}]
                    if request.system_prompt
                    else []
                ),
                {"role": "user", "content": request.prompt},
            ],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        try:
            req = urllib.request.Request(
                self.endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Codespace model route failed: {type(exc).__name__}") from exc
        choices = decoded.get("choices") or []
        if not choices:
            raise RuntimeError("Codespace model route returned invalid structured response")
        choice = choices[0]
        message = choice.get("message") or {}
        content = message.get("content")
        if not isinstance(content, str):
            raise RuntimeError("Codespace model route returned invalid structured response")
        usage = decoded.get("usage") or {}
        return GenerationResponse(
            content=content,
            model=decoded.get("model") or request.model or self.model,
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            },
            finish_reason=choice.get("finish_reason") or "stop",
            provider=self.provider_name,
        )


class UnixSocketHTTPConnection(http.client.HTTPConnection):
    """HTTP client connection pinned to a Unix-domain socket."""

    def __init__(self, socket_path: str) -> None:
        super().__init__("localhost", 80)
        self.socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.socket_path)
        self.sock = sock


class LlamaCppGenerationProvider(GenerationProvider):
    """Loopback-only / Unix-socket llama.cpp OpenAI-compatible provider."""

    def __init__(
        self,
        endpoint: str,
        *,
        model: str = "14b-q4_k_m",
        timeout_seconds: int = 120,
        unix_socket: str | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.unix_socket = unix_socket
        self._validate_endpoint()

    def _validate_endpoint(self) -> None:
        if self.unix_socket:
            path = Path(self.unix_socket)
            if not path.is_absolute():
                raise RuntimeError("offline llama.cpp Unix socket must be absolute")
            return
        parsed = urllib.parse.urlparse(self.endpoint)
        if parsed.scheme not in {"http", "https"}:
            raise RuntimeError("offline llama.cpp endpoint must use HTTP(S)")
        host = (parsed.hostname or "").lower().strip("[]")
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise RuntimeError("offline llama.cpp endpoint must be loopback-only")
        if parsed.username or parsed.password:
            raise RuntimeError("offline llama.cpp endpoint must not contain credentials")

    @property
    def provider_name(self) -> str:
        return "llama-cpp-loopback"

    def _post(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        if self.unix_socket:
            connection = UnixSocketHTTPConnection(self.unix_socket)
            connection.timeout = self.timeout_seconds
            connection.request(
                "POST",
                "/v1/chat/completions",
                body=body,
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            data = json.loads(response.read().decode("utf-8"))
            connection.close()
            if response.status != 200:
                raise RuntimeError(
                    f"llama.cpp loopback returned HTTP {response.status}"
                )
            return data

        path = urllib.parse.urlparse(self.endpoint).path.rstrip("/")
        if path.endswith("/chat/completions"):
            url = self.endpoint
        elif path.endswith("/v1"):
            url = self.endpoint.rstrip("/") + "/chat/completions"
        else:
            url = self.endpoint.rstrip("/") + "/v1/chat/completions"
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"llama.cpp loopback call failed: {type(exc).__name__}") from exc
        return data

    def health_check(self) -> bool:
        if self.unix_socket:
            return Path(self.unix_socket).is_socket()
        try:
            parsed = urllib.parse.urlparse(self.endpoint)
            url = parsed._replace(path="/health").geturl()
            with urllib.request.urlopen(url, timeout=min(5, self.timeout_seconds)) as response:
                return response.status == 200
        except (OSError, ValueError):
            return False

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        payload = {
            "model": request.model or self.model,
            "messages": [
                *(
                    [{"role": "system", "content": request.system_prompt}]
                    if request.system_prompt
                    else []
                ),
                {"role": "user", "content": request.prompt},
            ],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        decoded = self._post(payload)
        choices = decoded.get("choices") or []
        if not choices:
            raise RuntimeError("llama.cpp returned invalid structured response")
        choice = choices[0]
        message = choice.get("message") or {}
        content = message.get("content")
        if not isinstance(content, str):
            raise RuntimeError("llama.cpp returned invalid structured response")
        usage = decoded.get("usage") or {}
        return GenerationResponse(
            content=content,
            model=decoded.get("model") or request.model or self.model,
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            },
            finish_reason=choice.get("finish_reason") or "stop",
            provider=self.provider_name,
        )


class ProfileProvider:
    """Resolve exactly one provider for the active runtime profile."""

    def __init__(
        self,
        *,
        profile: str,
        repo_root: str | Path = ".",
        mock: bool = False,
        context: str = "16k",
    ) -> None:
        if profile not in {"codespace", "offline-workstation"}:
            raise ValueError("profile must be codespace or offline-workstation")
        self.profile = profile
        self.repo_root = Path(repo_root).resolve()
        self.context = context
        self.provider = self._resolve(mock=mock)

    def _load_config(self) -> dict[str, Any]:
        path = self.repo_root / ".codex" / "config.toml"
        if not path.is_file() or tomllib is None:
            return {}
        try:
            with path.open("rb") as handle:
                return tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError):
            return {}

    def _resolve(self, *, mock: bool) -> GenerationProvider:
        config = self._load_config()
        if mock:
            return MockGenerationProvider()
        if self.profile == "codespace":
            profile_config = config.get("profiles", {}).get("codespace", {})
            mock_provider = (
                MockGenerationProvider()
                if profile_config.get("mock_by_default") is True
                else None
            )
            return CodespaceGenerationProvider(
                endpoint=profile_config.get("llm_endpoint"),
                model=profile_config.get("model", "copilot-cloud"),
                mock=mock_provider,
            )

        offline = config.get("profiles", {}).get("offline-workstation", {})
        model = offline.get("model_filename") or offline.get("model", {}).get("filename") or "14b-q4_k_m"
        endpoint = offline.get("llm_endpoint") or "http://127.0.0.1:8080/v1"
        unix_socket = offline.get("unix_socket")
        return LlamaCppGenerationProvider(
            endpoint=endpoint,
            model=model,
            unix_socket=unix_socket,
        )

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        return self.provider.complete(request)

    def health_check(self) -> bool:
        return self.provider.health_check()
