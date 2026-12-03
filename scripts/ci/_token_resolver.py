"""Canonical token utility library for centralized token resolution.

This module provides a unified interface for token discovery, validation, and
scope checking across all scripts in the codebase. It eliminates code duplication
and ensures consistent token resolution patterns.

Example:
    >>> from scripts.ci._token_resolver import get_token, get_auth_header
    >>> token, source = get_token(required_elevated=True)
    >>> print(f"Using token from: {source}")
    >>> header = get_auth_header(token)
"""

import glob
import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence, Tuple

# Environment variable hierarchy for token resolution
CANONICAL_HIERARCHY: List[str] = [
    "CODEX_MASTER_KEY",
    "CODEX_BACKUP_KEY",
    "COPILOT_GITHUB_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
]

# Compatible names which have historically carried the Copilot session token.
TOKEN_SOURCE_ALIASES = {
    "COPILOT_GITHUB_TOKEN": ("GITHUB_COPILOT_API_TOKEN", "AGENT_GITHUB_TOKEN"),
}

# Token scope mappings
TOKEN_SCOPES = {
    "CODEX_MASTER_KEY": [
        "repo",
        "workflow",
        "actions:write",
        "security_events",
        "admin:org_hook",
    ],
    "CODEX_BACKUP_KEY": ["repo", "workflow", "actions:write"],
    "COPILOT_GITHUB_TOKEN": ["repo", "workflow"],
    "GH_TOKEN": ["repo"],
    "GITHUB_TOKEN": ["repo"],
}

OPERATION_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "read": ("repo",),
    "repository_read": ("repo",),
    "pull_request_write": ("repo",),
    "pr_comment": ("repo",),
    "issue_comment": ("repo",),
    "discussion_comment": ("repo",),
    "discussion_write": ("repo",),
    "workflow_dispatch": ("repo", "workflow"),
    "workflow_approval": ("repo", "workflow"),
    "repo_variable_write": ("repo", "workflow"),
    "admin_write": ("repo", "workflow"),
    "security_alert_write": ("repo", "security_events"),
}

ELEVATED_SOURCES = ("CODEX_MASTER_KEY", "CODEX_BACKUP_KEY")
OPERATION_SOURCES: dict[str, tuple[str, ...]] = {
    "workflow_dispatch": ELEVATED_SOURCES,
    "workflow_approval": ELEVATED_SOURCES,
    "repo_variable_write": ELEVATED_SOURCES,
    "admin_write": ELEVATED_SOURCES,
    "security_alert_write": ("CODEX_MASTER_KEY",),
}
WRITE_OPERATIONS = {
    "pull_request_write",
    "pr_comment",
    "issue_comment",
    "discussion_comment",
    "discussion_write",
    "workflow_dispatch",
    "workflow_approval",
    "repo_variable_write",
    "admin_write",
    "security_alert_write",
}


@dataclass(frozen=True)
class CredentialProbe:
    """Non-secret result of authenticating a candidate credential."""

    authenticated: bool
    scopes: tuple[str, ...] = ()
    error: str = ""
    repository_permissions: dict[str, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class CredentialResolution:
    """Resolved credential with a token-redacting representation."""

    token: str = field(repr=False, compare=False)
    source: str
    operation: str
    scopes: tuple[str, ...] = field(repr=True)
    authenticated: bool = field(default=True)
    repository: str | None = None

    def metadata(self) -> dict[str, object]:
        """Return audit-safe capability metadata without credential material."""
        return {
            "source": self.source,
            "operation": self.operation,
            "scopes": list(self.scopes),
            "authenticated": self.authenticated,
        }


CredentialValidator = Callable[[str], CredentialProbe]

# Configure logging
logger = logging.getLogger(__name__)


def resolve_app_private_key() -> tuple[str, str]:
    """Resolve a raw RSA PEM for GitHub App JWTs without logging secret material."""
    for name in (
        "_GITHUB_APP_PRIVATE_KEY_PEM",
        "_GITHUB_APP_PRIVATE_KEY",
        "GITHUB_APP_PRIVATE_KEY_PEM",
        "GITHUB_APP_PRIVATE_KEY",
    ):
        value = os.environ.get(name, "").strip()
        if not value:
            continue
        if value.startswith("-----BEGIN"):
            return value, name
        if value.startswith("SHA256:"):
            continue
        return "", name

    path_candidates = [
        os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH", "").strip(),
        os.environ.get("_GITHUB_APP_PRIVATE_KEY_PATH", "").strip(),
        str(Path.home() / ".config" / "codex" / "github-app.pem"),
    ]
    path_candidates.extend(sorted(glob.glob("/workspaces/cognitive-brain.*.private-key.pem")))

    seen: set[str] = set()
    for candidate in path_candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        path = Path(candidate).expanduser()
        if not path.is_file():
            continue
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value.startswith("-----BEGIN") and "PRIVATE KEY" in value:
            try:
                path.chmod(0o600)
            except OSError:
                logger.debug("Best-effort private-key chmod failed for %s", path)
            return value, str(path)

    return "", ""


def resolve_app_id() -> tuple[str, str]:
    """Resolve the numeric GitHub App ID from Codespaces or standard env names."""
    for name in ("_GITHUB_APP_ID", "GITHUB_APP_ID"):
        value = os.environ.get(name, "").strip()
        if value.isdecimal():
            return value, name
    return "", ""


def resolve_app_installation_id() -> tuple[str, str]:
    """Resolve the numeric GitHub App installation ID from Codespaces or standard env names."""
    for name in ("_GITHUB_APP_INSTALLATION_ID", "GITHUB_APP_INSTALLATION_ID"):
        value = os.environ.get(name, "").strip()
        if value.isdecimal():
            return value, name
    return "", ""


class TokenResolutionError(Exception):
    """Raised when no suitable token is available or scope validation fails."""

    pass


def _candidate_credentials(
    environ: Mapping[str, str] | None = None,
    *,
    include_aliases: bool = True,
) -> list[tuple[str, str]]:
    """Return token/source candidates in canonical order."""
    env = os.environ if environ is None else environ
    candidates: list[tuple[str, str]] = []
    for source in CANONICAL_HIERARCHY:
        names = (source, *TOKEN_SOURCE_ALIASES.get(source, ())) if include_aliases else (source,)
        for name in names:
            value = str(env.get(name, "") or "").strip()
            if value:
                candidates.append((value, name))
    return candidates


def iter_token_candidates(
    environ: Mapping[str, str] | None = None,
) -> list[tuple[str, str, bool]]:
    """Return unique credentials in canonical order for session-wide probing.

    The token value is intentionally retained only in the in-memory result.
    Callers must serialize source/validation metadata, never these tuples.
    """
    env = os.environ if environ is None else environ
    candidates: list[tuple[str, str, bool]] = []
    seen: set[str] = set()
    for token, source in _candidate_credentials(env):
        if token in seen:
            continue
        seen.add(token)
        candidates.append(
            (
                token,
                source,
                _canonical_source(source) in ELEVATED_SOURCES,
            )
        )
    return candidates


def _probe_credential(
    token: str,
    operation: str = "read",
    *,
    repository: str | None = None,
    timeout: float = 10.0,
) -> CredentialProbe:
    """Validate a token against an endpoint that also supports installation tokens."""
    repo = repository or os.environ.get("GITHUB_REPOSITORY", "Aries-Serpent/_codex_")
    if "/" not in repo:
        return CredentialProbe(False, error="repository slug is invalid")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "User-Agent": "codex-token-resolver/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            scopes = tuple(
                scope.strip()
                for scope in response.headers.get("X-OAuth-Scopes", "").split(",")
                if scope.strip()
            )
            payload = json.load(response)
            permissions = payload.get("permissions", {}) if isinstance(payload, dict) else {}
            safe_permissions = {
                name: value
                for name, value in permissions.items()
                if isinstance(name, str) and isinstance(value, bool)
            }
            can_write = any(
                safe_permissions.get(name) is True for name in ("push", "maintain", "admin")
            )
            if operation in WRITE_OPERATIONS and not can_write:
                return CredentialProbe(
                    False,
                    scopes,
                    "repository write capability is not verified",
                    safe_permissions,
                )
            return CredentialProbe(
                response.status == 200,
                scopes,
                repository_permissions=safe_permissions,
            )
    except urllib.error.HTTPError as exc:
        return CredentialProbe(False, error=f"authentication rejected (HTTP {exc.code})")
    except (OSError, TimeoutError, ValueError):
        return CredentialProbe(False, error="authentication probe failed")


def _coerce_probe(result: object) -> CredentialProbe:
    if isinstance(result, CredentialProbe):
        return result
    if isinstance(result, bool):
        return CredentialProbe(result)
    if isinstance(result, tuple) and result:
        authenticated = bool(result[0])
        scopes = tuple(str(scope) for scope in result[1]) if len(result) > 1 else ()
        return CredentialProbe(authenticated, scopes)
    raise TypeError("credential validator must return CredentialProbe or (bool, scopes)")


def resolve_credential(
    operation: str,
    *,
    required_scopes: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    validator: CredentialValidator | None = None,
    repository: str | None = None,
    preferred_source: str | None = None,
) -> CredentialResolution:
    """Resolve an authenticated token capable of a specific operation.

    Candidates are checked live in canonical order. Rejected or under-scoped
    ambient credentials are skipped. Exceptions contain capability/source
    metadata only, never credential values.
    """
    try:
        operation_scopes = OPERATION_CAPABILITIES[operation]
    except KeyError as exc:
        raise ValueError(f"Unsupported GitHub operation '{operation}'.") from exc

    required = tuple(dict.fromkeys((*operation_scopes, *(required_scopes or ()))))
    probe = validator or _probe_credential
    for token, source in _candidate_credentials(environ):
        if preferred_source is not None and source != preferred_source:
            continue
        is_valid, _ = validate_token(token)
        if not is_valid:
            continue
        canonical_source = _canonical_source(source)
        allowed_sources = OPERATION_SOURCES.get(operation)
        if allowed_sources and canonical_source not in allowed_sources:
            continue
        declared_scopes = tuple(TOKEN_SCOPES.get(canonical_source, ("repo",)))
        if not set(required).issubset(declared_scopes):
            continue
        try:
            result = _coerce_probe(
                probe(token) if validator else probe(token, operation, repository=repository)
            )
        except Exception:
            continue
        if not result.authenticated:
            continue
        if (
            validator is None
            and operation in WRITE_OPERATIONS
            and not any(
                result.repository_permissions.get(name) is True
                for name in ("push", "maintain", "admin")
            )
        ):
            continue
        live_scopes = result.scopes
        if live_scopes and not set(required).issubset(live_scopes):
            continue
        return CredentialResolution(
            token=token,
            source=source,
            operation=operation,
            scopes=tuple(dict.fromkeys((*declared_scopes, *live_scopes))),
            authenticated=True,
            repository=repository,
        )

    requirements = ", ".join(required) or "authentication"
    raise TokenResolutionError(
        f"No authenticated GitHub credential can perform '{operation}' "
        f"(required capability: {requirements})."
    )


def _canonical_source(source: str) -> str:
    for canonical, aliases in TOKEN_SOURCE_ALIASES.items():
        if source == canonical or source in aliases:
            return canonical
    return source


def run_gh(
    args: Sequence[str],
    *,
    operation: str = "read",
    credential: CredentialResolution | None = None,
    validator: CredentialValidator | None = None,
    environ: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    repository: str | None = None,
    preferred_source: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``gh`` with a resolved token, without shell or credential leakage."""
    if isinstance(args, (str, bytes)) or not args:
        raise ValueError("gh arguments must be a non-empty sequence")
    if credential is None:
        resolved = resolve_credential(
            operation,
            environ=environ,
            validator=validator,
            repository=repository,
            preferred_source=preferred_source,
        )
    else:
        candidates = set(_candidate_credentials(environ))
        if (credential.token, credential.source) not in candidates:
            raise TokenResolutionError(
                f"Supplied credential is stale or absent from the session for '{operation}'."
            )
        if (
            repository is not None
            and credential.repository is not None
            and credential.repository != repository
        ):
            raise TokenResolutionError(
                f"Supplied credential was resolved for a different repository: {operation}."
            )
        required = OPERATION_CAPABILITIES.get(operation)
        if required is None:
            raise ValueError(f"Unsupported GitHub operation '{operation}'.")
        if (
            not credential.authenticated
            or credential.operation != operation
            or not set(required).issubset(credential.scopes)
        ):
            raise TokenResolutionError(f"Supplied credential is not validated for '{operation}'.")
        canonical_source = _canonical_source(credential.source)
        allowed_sources = OPERATION_SOURCES.get(operation)
        if allowed_sources and canonical_source not in allowed_sources:
            raise TokenResolutionError(f"Supplied credential source cannot perform '{operation}'.")
        probe = validator or _probe_credential
        try:
            live = _coerce_probe(
                probe(credential.token)
                if validator
                else probe(credential.token, operation, repository=repository)
            )
        except Exception as exc:
            raise TokenResolutionError(
                f"Unable to validate supplied credential for '{operation}'."
            ) from exc
        if not live.authenticated or (live.scopes and not set(required).issubset(live.scopes)):
            raise TokenResolutionError(
                f"Supplied credential authentication failed for '{operation}'."
            )
        if (
            validator is None
            and operation in WRITE_OPERATIONS
            and not any(
                live.repository_permissions.get(name) is True
                for name in ("push", "maintain", "admin")
            )
        ):
            raise TokenResolutionError(
                f"Supplied credential write capability is not verified for '{operation}'."
            )
        resolved = credential
    child_env = dict(os.environ if environ is None else environ)
    for name in (*CANONICAL_HIERARCHY, "AGENT_GITHUB_TOKEN", "GITHUB_COPILOT_API_TOKEN"):
        child_env.pop(name, None)
    child_env["GH_TOKEN"] = resolved.token
    child_env["GH_PROMPT_DISABLED"] = "1"
    child_env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["gh", *(str(arg) for arg in args)],
        capture_output=True,
        cwd=cwd,
        env=child_env,
        shell=False,
        text=True,
        timeout=timeout,
    )


safe_gh_run = run_gh


def validate_token(token: str) -> Tuple[bool, str]:
    """Validate that a token exists and is not empty.

    Args:
        token: The token string to validate.

    Returns:
        Tuple of (is_valid, message) where is_valid is True if token is valid.

    Raises:
        None
    """
    if not token or not isinstance(token, str):
        return False, "Token must be a non-empty string"
    if len(token.strip()) == 0:
        return False, "Token cannot be empty or whitespace-only"
    return True, "Token is valid"


def get_token_source() -> str:
    """Return the name of the environment variable providing the current token.

    Scans CANONICAL_HIERARCHY in order and returns the name of the first
    available token source found.

    Returns:
        String name of the token source (e.g., "CODEX_MASTER_KEY")

    Raises:
        TokenResolutionError: If no token source is available.
    """
    for token, source in _candidate_credentials():
        is_valid, _ = validate_token(token)
        if is_valid:
            return source
    raise TokenResolutionError(
        "No token available. Please set one of: " + ", ".join(CANONICAL_HIERARCHY[:2])
    )


def get_token(required_elevated: bool = False) -> Tuple[Optional[str], str]:
    """Return the best available token with validation.

    Scans environment variables in CANONICAL_HIERARCHY order and returns
    the first available token. If required_elevated is True, github.token
    (insufficient scope) will not be returned.

    Args:
        required_elevated: If True, only tokens with elevated scope are returned.
                          This excludes GH_TOKEN and GITHUB_TOKEN variants.

    Returns:
        Tuple of (token_value, token_source_name)

    Raises:
        TokenResolutionError: If no suitable token is available.
    """
    # Determine which sources are acceptable
    acceptable_sources = CANONICAL_HIERARCHY
    if required_elevated:
        acceptable_sources = CANONICAL_HIERARCHY[:2]  # Only CODEX keys

    # Scan hierarchy
    for token, source in _candidate_credentials():
        if source not in acceptable_sources and not any(
            source in TOKEN_SOURCE_ALIASES.get(name, ()) for name in acceptable_sources
        ):
            continue
        is_valid, _ = validate_token(token)
        if is_valid:
            return token, source

    # No token found
    if required_elevated:
        raise TokenResolutionError(
            "No elevated token available. Required scopes: "
            "repo, workflow, actions:write, security_events. "
            "Please set CODEX_MASTER_KEY or CODEX_BACKUP_KEY."
        )
    else:
        raise TokenResolutionError(
            "No token available. Please set one of: " + ", ".join(CANONICAL_HIERARCHY)
        )


def _source_for_token(token: Optional[str]) -> Optional[str]:
    """Return the env var name that currently owns *token* if it is present.

    This keeps token scope checks tied to the actual token value rather than
    whichever source happens to be active in the environment.
    """
    if not isinstance(token, str):
        return None
    token = token.strip()
    if not token:
        return None
    for candidate, source in _candidate_credentials():
        if candidate == token:
            return source
    return None


def get_token_scope(token: Optional[str] = None) -> str:
    """Return the detected scope level of the token.

    Determines scope level based on which environment variable the token
    came from. This is a static determination, not an API call.

    Args:
        token: Optional token to check. If not provided, uses current token.

    Returns:
        String scope level: "elevated", "standard", or "fallback"
        - elevated: CODEX_MASTER_KEY (repo + workflow + actions:write + security_events)
        - standard: CODEX_BACKUP_KEY (repo + workflow) or explicit github.token
        - fallback: GITHUB_TOKEN (limited scopes)

    Raises:
        TokenResolutionError: If token cannot be determined and none provided.
    """
    source: str | None
    if token is None:
        try:
            token, source = get_token()
        except TokenResolutionError:
            return "fallback"
    else:
        source = _source_for_token(token)
        if source is None:
            try:
                _, source = get_token(required_elevated=False)
            except TokenResolutionError:
                return "fallback"

    source = _canonical_source(source) if source is not None else None
    if source == "CODEX_MASTER_KEY":
        return "elevated"
    if source == "CODEX_BACKUP_KEY":
        return "standard"
    if source == "GH_TOKEN":
        return "standard"
    if source == "GITHUB_TOKEN":
        return "fallback"
    return "fallback"


def validate_token_scope(token: Optional[str], required_scopes: List[str]) -> Tuple[bool, str]:
    """Validate that a token has the required scopes.

    Determines required scopes based on the token source and compares with
    the provided required_scopes list. This is a static determination based
    on known scope mappings.

    Args:
        token: Token to validate. If None, uses current token source.
        required_scopes: List of required scope names.

    Returns:
        Tuple of (is_valid, message) where is_valid is True if scopes match.

    Raises:
        TokenResolutionError: If token source cannot be determined.
    """
    source: str | None
    if token is None:
        try:
            token, source = get_token(required_elevated=False)
        except TokenResolutionError as e:
            return False, f"Cannot determine token source: {e}"
    else:
        source = _source_for_token(token)
        if source is None:
            try:
                _, source = get_token(required_elevated=False)
            except TokenResolutionError as e:
                return False, f"Cannot determine token source: {e}"

    source = _canonical_source(source) if source is not None else None
    available_scopes = TOKEN_SCOPES.get(source, ["repo"])
    missing_scopes = [s for s in required_scopes if s not in available_scopes]

    if missing_scopes:
        return (
            False,
            f"Token from {source} missing scopes: {', '.join(missing_scopes)}. "
            f"Available: {', '.join(available_scopes)}",
        )

    return True, f"Token from {source} has all required scopes"


def get_auth_header(token: Optional[str] = None) -> str:
    """Return a properly formatted Authorization header for API calls.

    Creates an Authorization header string suitable for use in HTTP requests
    to GitHub APIs. Falls back to current token if not provided.

    Args:
        token: Optional token to use. If not provided, uses current token.

    Returns:
        String "Authorization: token <token_value>" or error header if no token.

    Raises:
        TokenResolutionError: If no token available and none provided.
    """
    if token is None:
        token, _ = get_token()

    if not token:
        raise TokenResolutionError("No token available for Authorization header")

    return f"Authorization: token {token}"


def log_token_usage(context: str, required_elevated: bool = False) -> None:
    """Log which token is being used and why (with audit trail).

    Logs the token source and context for audit purposes. DOES NOT log the
    actual token value or any sensitive information.

    Args:
        context: Description of why token is being used (e.g., "Writing repo var").
        required_elevated: Whether elevated scope token is required.

    Returns:
        None

    Raises:
        TokenResolutionError: If no suitable token available.
    """
    try:
        token, source = get_token(required_elevated=required_elevated)
        scope = get_token_scope(token)
        logger.info(f"Using token: source={source}, scope={scope}, context={context}")
    except TokenResolutionError as e:
        logger.error(f"Token resolution failed: {e}")
        raise


__all__ = [
    "CANONICAL_HIERARCHY",
    "CredentialProbe",
    "CredentialResolution",
    "OPERATION_CAPABILITIES",
    "iter_token_candidates",
    "resolve_credential",
    "run_gh",
    "safe_gh_run",
    "resolve_app_private_key",
    "resolve_app_id",
    "resolve_app_installation_id",
    "get_token",
    "get_token_source",
    "get_token_scope",
    "validate_token_scope",
    "get_auth_header",
    "validate_token",
    "log_token_usage",
    "TokenResolutionError",
]
