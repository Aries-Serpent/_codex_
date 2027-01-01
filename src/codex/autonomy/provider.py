"""Profile-aware generation providers and exact context-token budgets."""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol, runtime_checkable

from .profile import CODESPACE_PROFILE, canonical_profile_name

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.12 is required
    tomllib = None  # type: ignore[assignment]


MAX_MODEL_RESPONSE_BYTES = 4 * 1024 * 1024


def _resolve_loopback_http_addresses(endpoint: str) -> frozenset[str] | None:
    try:
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in {"http", "https"}:
            return None
        host = (parsed.hostname or "").lower().strip("[]")
        if not host or parsed.username or parsed.password:
            return None
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None:
            return frozenset({host}) if literal.is_loopback else None
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        resolved: set[str] = set()
        for entry in addresses:
            address = entry[4][0]
            if isinstance(address, str):
                resolved.add(address.split("%", 1)[0])
        if not resolved:
            return None
        loopback = {address for address in resolved if ipaddress.ip_address(address).is_loopback}
        return frozenset(loopback) if loopback and len(loopback) == len(resolved) else None
    except (OSError, socket.gaierror, ValueError):
        return None


def _is_loopback_http_endpoint(endpoint: str) -> bool:
    return _resolve_loopback_http_addresses(endpoint) is not None


def _validate_unix_socket_path(
    unix_socket: str | Path, runtime_root: str | Path | None = None
) -> Path:
    candidate = Path(unix_socket).expanduser()
    if not candidate.is_absolute():
        raise RuntimeError("offline llama.cpp Unix socket must be absolute")
    candidate = Path(os.path.abspath(os.fspath(candidate)))
    for path in (candidate, *candidate.parents):
        if path == Path(path.anchor):
            break
        if path.is_symlink():
            raise RuntimeError("offline llama.cpp Unix socket path must not contain symlinks")
    roots: list[Path] = []
    if runtime_root is not None:
        root = Path(runtime_root).resolve(strict=False)
        roots.extend((root / ".codex" / "runtime", root / ".codex" / "sockets"))
    roots.extend((Path("/run/codex"),))
    if hasattr(os, "getuid"):
        roots.append(Path("/run/user") / str(os.getuid()) / "codex")
    resolved_candidate = candidate.resolve(strict=False)
    if not any(resolved_candidate == root or root in resolved_candidate.parents for root in roots):
        raise RuntimeError(
            "offline llama.cpp Unix socket is outside the approved runtime directory"
        )
    return resolved_candidate


def _read_bounded_response(response: Any, *, limit: int = MAX_MODEL_RESPONSE_BYTES) -> bytes:
    raw = response.read(limit + 1)
    if len(raw) > limit:
        raise RuntimeError("llama.cpp loopback response exceeded 4 MiB")
    return raw


def _decode_provider_response(raw: bytes) -> dict[str, Any]:
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("llama.cpp returned invalid structured response") from exc
    if not isinstance(decoded, dict):
        raise RuntimeError("llama.cpp returned invalid structured response")
    return decoded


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

    def __post_init__(self) -> None:
        actual = sum(slot.tokens for slot in self.slots)
        if actual != self.total:
            raise ValueError(f"{self.name} budget mismatch: slots={actual}, total={self.total}")

    def slot(self, name: str) -> BudgetSlot:
        for slot in self.slots:
            if slot.name == name:
                return slot
        raise KeyError(f"unknown budget slot: {name}")

    def validate_usage(self, *, prompt_tokens: int, response_tokens: int) -> None:
        if prompt_tokens < 0 or response_tokens < 0:
            raise ValueError("prompt and response token usage must be non-negative")
        response_limit = self.slot("response").tokens
        reserve = self.slot("reserve").tokens
        if response_tokens > response_limit:
            raise ValueError(f"{self.name} response budget exceeds " f"{response_limit} tokens")
        if prompt_tokens + response_tokens + reserve > self.total:
            raise ValueError(
                f"{self.name} prompt/response usage exceeds "
                f"{self.total - reserve} available tokens"
            )


TOKEN_BUDGETS: dict[str, TokenBudget] = {
    "8k": TokenBudget(
        "8k",
        8_000,
        (
            BudgetSlot("policy", 400),
            BudgetSlot("goal", 300),
            BudgetSlot("plan", 600),
            BudgetSlot("ast", 2_500),
            BudgetSlot("episodic", 400),
            BudgetSlot("diff", 800),
            BudgetSlot("evidence", 800),
            BudgetSlot("response", 1_200),
            BudgetSlot("reserve", 1_000),
        ),
    ),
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
    max_tokens: int = 1200
    temperature: float = 0.0
    model: str | None = None
    metadata: Mapping[str, Any] | None = None
    budget_name: str = "8k"
    slot_usage: Mapping[str, int] | None = None


@dataclass(frozen=True, slots=True)
class GenerationResponse:
    content: str
    model: str
    usage: dict[str, int]
    finish_reason: str = "stop"
    provider: str = "unknown"


@runtime_checkable
class CandidateProvider(Protocol):
    """Structural protocol for a candidate-generation provider lane."""

    @property
    def provider_name(self) -> str:
        ...

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        ...

    def health_check(self) -> bool:
        ...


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
        if self.endpoint:
            parsed = urllib.parse.urlparse(self.endpoint)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise RuntimeError("Codespace LLM endpoint must use HTTP(S)")
            if parsed.username or parsed.password:
                raise RuntimeError("Codespace LLM endpoint must not contain credentials")

    @property
    def provider_name(self) -> str:
        return "codespace-cloud"

    def health_check(self) -> bool:
        return self.mock is not None or bool(self.endpoint)

    def _post(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("Codespace LLM endpoint is not configured")
        parsed = urllib.parse.urlparse(self.endpoint)
        hostname = parsed.hostname
        if not hostname:
            raise RuntimeError("Codespace LLM endpoint must include a host")
        connection_type = (
            http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        )
        connection = connection_type(
            hostname,
            parsed.port,
            timeout=self.timeout_seconds,
        )
        request_path = parsed.path or "/"
        if parsed.query:
            request_path = f"{request_path}?{parsed.query}"
        try:
            connection.request(
                "POST",
                request_path,
                body=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            raw = response.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise RuntimeError("Codespace model response exceeded 4 MiB")
            if response.status != 200:
                raise RuntimeError(f"Codespace model route returned HTTP {response.status}")
            decoded = json.loads(raw.decode("utf-8"))
            if not isinstance(decoded, dict):
                raise RuntimeError("Codespace model route returned invalid JSON object")
            return decoded
        finally:
            connection.close()

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        if self.mock is not None:
            return self.mock.complete(request)
        if not self.endpoint:
            raise RuntimeError("Codespace LLM endpoint is not configured")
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
            decoded = self._post(payload)
        except (OSError, ValueError, json.JSONDecodeError, http.client.HTTPException) as exc:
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


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        request: urllib.request.Request,
        fp: Any,
        code: int,
        message: str,
        headers: Any,
        new_url: str,
    ) -> None:
        del request, fp, code, message, headers, new_url
        return None


def _open_no_redirect(request: urllib.request.Request, *, timeout: float) -> Any:
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _RejectRedirectHandler(),
    )
    return opener.open(request, timeout=timeout)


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
        model_path: str | Path | None = None,
        model_sha256: str | None = None,
        socket_root: str | Path | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.unix_socket = unix_socket
        self.model_path: Path | None
        if model_path:
            candidate_model_path = Path(model_path).expanduser()
            self.model_path = candidate_model_path.absolute()
        else:
            self.model_path = None
        self.model_sha256 = model_sha256.lower() if model_sha256 else None
        self.socket_root = (
            Path(socket_root).resolve(strict=False) if socket_root is not None else None
        )
        self._validated_loopback_addresses: frozenset[str] | None = None
        self._validate_endpoint()

    def _verify_model_pin(self) -> None:
        if self.model_path is None or self.model_sha256 is None:
            raise RuntimeError("offline llama.cpp model pin is not configured")
        for path in (self.model_path, *self.model_path.parents):
            if path == Path(path.anchor):
                break
            if path.is_symlink():
                raise RuntimeError("offline llama.cpp model path must not contain a symlink")
        if not self.model_path.is_file():
            raise RuntimeError("offline llama.cpp pinned GGUF is missing")
        digest = hashlib.sha256()
        with self.model_path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest().lower() != self.model_sha256:
            raise RuntimeError("offline llama.cpp pinned GGUF SHA256 mismatch")

    def _validate_endpoint(self) -> None:
        if self.unix_socket:
            self.unix_socket = str(_validate_unix_socket_path(self.unix_socket, self.socket_root))
            return
        parsed = urllib.parse.urlparse(self.endpoint)
        if parsed.scheme not in {"http", "https"}:
            raise RuntimeError("offline llama.cpp endpoint must use HTTP(S)")
        addresses = _resolve_loopback_http_addresses(self.endpoint)
        if addresses is None:
            raise RuntimeError("offline llama.cpp endpoint must be loopback-only")
        self._validated_loopback_addresses = addresses

    def _ensure_loopback_resolution(self) -> None:
        addresses = _resolve_loopback_http_addresses(self.endpoint)
        if addresses is None or addresses != self._validated_loopback_addresses:
            raise RuntimeError("offline llama.cpp loopback resolution changed")

    def _pinned_http_url(self, url: str) -> tuple[str, str]:
        if not self._validated_loopback_addresses:
            raise RuntimeError("offline llama.cpp loopback address is not pinned")
        parsed = urllib.parse.urlparse(url)
        address = sorted(self._validated_loopback_addresses)[0]
        host_header = parsed.netloc
        numeric_host = f"[{address}]" if ":" in address else address
        netloc = numeric_host
        if parsed.port is not None:
            netloc = f"{numeric_host}:{parsed.port}"
        return parsed._replace(netloc=netloc).geturl(), host_header

    @property
    def provider_name(self) -> str:
        return "llama-cpp-loopback"

    def _post(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        if self.unix_socket:
            connection = UnixSocketHTTPConnection(self.unix_socket)
            connection.timeout = self.timeout_seconds
            try:
                connection.request(
                    "POST",
                    "/v1/chat/completions",
                    body=body,
                    headers={"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                if response.status != 200:
                    raise RuntimeError(f"llama.cpp loopback returned HTTP {response.status}")
                raw = _read_bounded_response(response)
                return _decode_provider_response(raw)
            finally:
                connection.close()

        path = urllib.parse.urlparse(self.endpoint).path.rstrip("/")
        if path.endswith("/chat/completions"):
            url = self.endpoint
        elif path.endswith("/v1"):
            url = self.endpoint.rstrip("/") + "/chat/completions"
        else:
            url = self.endpoint.rstrip("/") + "/v1/chat/completions"
        self._ensure_loopback_resolution()
        pinned_url, host_header = self._pinned_http_url(url)
        req = urllib.request.Request(
            pinned_url,
            data=body,
            headers={"Content-Type": "application/json", "Host": host_header},
            method="POST",
        )
        try:
            with _open_no_redirect(req, timeout=self.timeout_seconds) as response:
                status = getattr(response, "status", None)
                if status is not None and status != 200:
                    raise RuntimeError(f"llama.cpp loopback returned HTTP {status}")
                raw = _read_bounded_response(response)
                data = _decode_provider_response(raw)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"llama.cpp loopback returned HTTP {exc.code}") from exc
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"llama.cpp loopback call failed: {type(exc).__name__}") from exc
        return data

    def health_check(self) -> bool:
        try:
            self._verify_model_pin()
        except RuntimeError:
            return False
        if self.unix_socket:
            return Path(self.unix_socket).is_socket()
        try:
            self._ensure_loopback_resolution()
            parsed = urllib.parse.urlparse(self.endpoint)
            url = parsed._replace(path="/health").geturl()
            pinned_url, host_header = self._pinned_http_url(url)
            request = urllib.request.Request(
                pinned_url, headers={"Host": host_header}, method="GET"
            )
            with _open_no_redirect(request, timeout=min(5, self.timeout_seconds)) as response:
                return response.status == 200
        except (OSError, ValueError):
            return False

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        self._verify_model_pin()
        if self.unix_socket and not Path(self.unix_socket).is_socket():
            raise RuntimeError("offline llama.cpp Unix socket is unavailable")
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
        choices = decoded.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise RuntimeError("llama.cpp returned invalid structured response")
        choice = choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            raise RuntimeError("llama.cpp returned invalid structured response")
        content = message.get("content")
        if not isinstance(content, str):
            raise RuntimeError("llama.cpp returned invalid structured response")
        usage = decoded.get("usage") or {}
        if not isinstance(usage, dict):
            raise RuntimeError("llama.cpp returned invalid structured response")
        try:
            normalized_usage = {
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            }
        except (TypeError, ValueError) as exc:
            raise RuntimeError("llama.cpp returned invalid structured response") from exc
        return GenerationResponse(
            content=content,
            model=decoded.get("model") or request.model or self.model,
            usage=normalized_usage,
            finish_reason=choice.get("finish_reason") or "stop",
            provider=self.provider_name,
        )


def _profile_config(config: Mapping[str, Any], name: str) -> dict[str, Any]:
    if "profiles" not in config:
        return {}
    profiles = config.get("profiles")
    if not isinstance(profiles, dict):
        raise RuntimeError("invalid .codex/config.toml: profiles must be a table")
    canonical = canonical_profile_name(name)
    source_name = canonical
    profile = profiles.get(canonical)
    if profile is None and canonical == CODESPACE_PROFILE:
        source_name = "codespace"
        profile = profiles.get(source_name)
    if profile is not None and not isinstance(profile, dict):
        raise RuntimeError(f"invalid .codex/config.toml: profiles.{source_name} must be a table")
    return profile if isinstance(profile, dict) else {}


class ProfileProvider:
    """Resolve exactly one provider for the active runtime profile."""

    def __init__(
        self,
        *,
        profile: str,
        repo_root: str | Path = ".",
        mock: bool = False,
        context: str = "8k",
        control_plane: Any | None = None,
    ) -> None:
        canonical = canonical_profile_name(profile)
        if canonical not in {CODESPACE_PROFILE, "offline-workstation"}:
            raise ValueError("profile must be github-codespace-4c or offline-workstation")
        self.profile = canonical
        self.repo_root = Path(repo_root).resolve()
        self.context = context
        self.control_plane = control_plane
        self.provider = self._resolve(mock=mock)

    def _load_config(self) -> dict[str, Any]:
        codex_dir = self.repo_root / ".codex"
        path = codex_dir / "config.toml"
        for component in (codex_dir, path):
            if component.is_symlink():
                raise RuntimeError("symlinked .codex/config.toml components are prohibited")
        if not codex_dir.exists():
            return {}
        if not codex_dir.is_dir():
            raise RuntimeError("invalid .codex/config.toml: .codex is not a directory")
        if not path.exists():
            return {}
        if not path.is_file():
            raise RuntimeError("invalid .codex/config.toml: config path is not a regular file")
        if tomllib is None:
            raise RuntimeError("invalid .codex/config.toml: TOML support is unavailable")
        try:
            with path.open("rb") as handle:
                return tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise RuntimeError("invalid .codex/config.toml: malformed TOML") from exc
        except OSError as exc:
            raise RuntimeError("could not read .codex/config.toml") from exc

    def _resolve(self, *, mock: bool) -> GenerationProvider:
        config = self._load_config()
        if mock:
            return MockGenerationProvider()
        if self.profile == CODESPACE_PROFILE:
            profile_config = _profile_config(config, CODESPACE_PROFILE)
            return CodespaceGenerationProvider(
                endpoint=profile_config.get("llm_endpoint"),
                model=profile_config.get("model", "copilot-cloud"),
            )

        offline = _profile_config(config, "offline-workstation")
        model_value = offline.get("model", {})
        model_config = model_value if isinstance(model_value, dict) else {}
        model = offline.get("model_filename") or model_config.get("filename") or "14b-q4_k_m"
        endpoint = offline.get("llm_endpoint") or "http://127.0.0.1:8080/v1"
        unix_socket = offline.get("unix_socket")
        model_sha256 = str(model_config.get("sha256", "") or "").lower()
        local_path_value = str(model_config.get("local_path", "") or "").strip()
        model_path = None
        if local_path_value:
            candidate = Path(local_path_value).expanduser()
            model_path = (
                candidate.absolute()
                if candidate.is_absolute()
                else (self.repo_root / candidate).absolute()
            )
        return LlamaCppGenerationProvider(
            endpoint=endpoint,
            model=model,
            unix_socket=unix_socket,
            socket_root=self.repo_root,
            model_path=model_path,
            model_sha256=model_sha256 or None,
        )

    def complete(self, request: GenerationRequest) -> GenerationResponse:
        budget_name = request.budget_name or self.context
        budget = TOKEN_BUDGETS.get(budget_name)
        if budget is None:
            raise ValueError(f"unknown token budget: {budget_name}")
        if budget is not None:
            prompt_tokens = max(
                1, (len(request.prompt or "") + len(request.system_prompt or "")) // 4
            )
            budget.validate_usage(
                prompt_tokens=prompt_tokens,
                response_tokens=request.max_tokens,
            )
            if request.slot_usage:
                known = {slot.name for slot in budget.slots}
                if set(request.slot_usage) - known:
                    raise ValueError("generation request contains unknown token-budget slots")
                for name, used in request.slot_usage.items():
                    if used < 0 or used > budget.slot(name).tokens:
                        raise ValueError(
                            f"{budget.name} slot '{name}' exceeds its "
                            f"{budget.slot(name).tokens}-token ceiling"
                        )
                if sum(request.slot_usage.values()) > budget.total:
                    raise ValueError(f"{budget.name} slot usage exceeds {budget.total} tokens")
        if self.control_plane is not None:
            circuit = self.control_plane.model_circuit
            if not circuit.can_call():
                if circuit.state == "open":
                    raise RuntimeError("model circuit is open")
                raise RuntimeError("model circuit half-open probe is unavailable")
        try:
            response = self.provider.complete(request)
        except Exception as exc:
            if self.control_plane is not None:
                self.control_plane.record_tool_failure(kind="model", reason=str(exc))
            raise
        if self.control_plane is not None:
            self.control_plane.record_model_success()
        return response

    def health_check(self) -> bool:
        return self.provider.health_check()
