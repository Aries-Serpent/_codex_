#!/usr/bin/env python3
"""Create and safely rehydrate standalone cross-session state bundles."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, cast

STATE_DIR = ".state"
MANIFEST_NAME = f"{STATE_DIR}/session_startup_packet.json"
LEDGER_NAME = f"{STATE_DIR}/ledger.jsonl"
FIXED_TIMESTAMP = "1980-01-01T00:00:00Z"
MAX_STATE_FILES = 350
MAX_STATE_FILE_BYTES = 25 * 1024 * 1024
MAX_STATE_BUNDLE_BYTES = 128 * 1024 * 1024
CATALOG_ROOT = Path(__file__).resolve().parents[1]

SOURCE_ONLY_DIRS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
SOURCE_ONLY_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
    ".log",
    ".bak",
    ".swp",
}
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".utf8",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".config",
    ".html",
    ".htm",
}

EMAIL_PATTERN = re.compile(
    r"(?<![\w.+%-])[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+"
    r"(?:\.[A-Za-z0-9-]+)*(?:\.[A-Za-z]{2,})(?![\w.-])",
    re.IGNORECASE,
)
EMAIL_IN_FILENAME_PATTERN = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    re.IGNORECASE,
)
EMAIL_IN_FILENAME_PATTERN = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    re.IGNORECASE,
)
LIVE_URL_PATTERN = re.compile(
    r"(?i)\b(?:https?|wss?)://[^\s<>'\")\]}]+",
)
SSN_PATTERN = re.compile(
    r"(?!000|666|9\d{2})\d{3}-\d{2}-\d{4}",
)
US_PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+1[-.\s]?)?(?:\(?[2-9]\d{2}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"
)
PHONE_PATTERN = US_PHONE_PATTERN
INTERNATIONAL_PHONE_PATTERN = re.compile(r"(?<!\d)\+[1-9]\d{1,2}(?:[ .-]?\(?\d{1,4}\)?){2,4}(?!\d)")
IPV4_PATTERN = re.compile(
    r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}" r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
)
BEARER_VALUE_PATTERN = re.compile(r"(?i)\bbearer\s+(?:[A-Za-z0-9._~+/=-]+|\*{3,})")
MASKED_SECRET_PATTERN = re.compile(r"\*{3,}")
SHA256_PATTERN = re.compile(r"\b[0-9a-fA-F]{64}\b")
XML_CREDENTIAL_PATTERN = re.compile(
    r"<(?P<tag>"
    r"(?:password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer[_-]?token|"
    r"authorization|credential|client[_-]?secret|signing[_-]?key|"
    r"shared[_-]?access[_-]?signature)"
    r")\b[^>]*>.*?</(?P=tag)>",
    re.IGNORECASE | re.DOTALL,
)
XML_CREDENTIAL_ATTRIBUTE_PATTERN = re.compile(
    r"<(?:password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer[_-]?token|"
    r"authorization|credential|client[_-]?secret|signing[_-]?key|"
    r"shared[_-]?access[_-]?signature)\b[^<>]*>",
    re.IGNORECASE,
)
HTML_CREDENTIAL_ATTRIBUTE_PATTERN = re.compile(
    r"<[^<>]*\b(?:name|id|type|autocomplete)\s*=\s*[\"']?"
    r"(?:password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer[_-]?token|"
    r"authorization|credential|client[_-]?secret|signing[_-]?key|"
    r"shared[_-]?access[_-]?signature)[^<>]*>",
    re.IGNORECASE,
)
STRUCTURED_TAG_PATTERN = re.compile(r"<[^<>]+>", re.DOTALL)
JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
GITHUB_TOKEN_PATTERN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{36,})\b"
)
PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"
    r".*?"
    r"-----END (?:[A-Z0-9]+ )?PRIVATE KEY-----",
    re.DOTALL,
)
CREDENTIAL_ASSIGNMENT_PATTERN = re.compile(r"""(?ix)
    (?<![a-z0-9_-])
    (?P<name>
        "[^"\r\n]+" |
        '[^'\r\n]+' |
        [a-z][a-z0-9_-]*
    )
    \s*(?:[:=])\s*
    (?P<value>
        "[^"\r\n]*" |
        '[^'\r\n]*' |
        [^\r\n,;|&\)\]\}]*?
        (?=
            \s+[a-z][a-z0-9_-]*\s*(?:[:=]) |
            [,\;|&\)\]\}] |
            $
        )
    )
    """)
CONTROL_JSON_PATTERN = re.compile(r"""(?ix)
    ,"?\s*(?:live_actions|live_action|mcp_servers|mcp_server|deployment_authorized|deployment|api_plugins|tenant_mutation|execute|mutate|network_calls|package_install|bootstrap_execution)\s*"?\s*:
    \s*(?:\[[^\]]*\]|\{[^{}]*\}|true|false|"(?:\\.|[^"])*"|[^,}\]]*)
    |
    "?(?:live_actions|live_action|mcp_servers|mcp_server|deployment_authorized|deployment|api_plugins|tenant_mutation|execute|mutate|network_calls|package_install|bootstrap_execution)"?\s*:
    \s*(?:\[[^\]]*\]|\{[^{}]*\}|true|false|"(?:\\.|[^"])*"|[^,}\]]*)
    """)


class StateBundleError(ValueError):
    """Raised when a state bundle or manifest is unsafe or inconsistent."""


def _compact_key(key: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


FORBIDDEN_CONTROL_FIELDS = {
    "liveactions",
    "liveaction",
    "apiplugins",
    "mcpservers",
    "mcpserver",
    "deployment",
    "deployments",
    "deploymentauthorized",
    "tenantmutation",
    "mutatetenant",
    "mutate",
    "productionproof",
    "workflowdispatch",
    "externalendpoint",
    "externalendpoints",
    "livedataverse",
    "livequery",
    "networkcalls",
}


def _is_secret_key(key: object) -> bool:
    compact = _compact_key(key)
    markers = (
        "password",
        "passwd",
        "secret",
        "apikey",
        "privatekey",
        "accesstoken",
        "refreshtoken",
        "bearertoken",
        "oauth",
        "authorization",
        "credential",
        "authtoken",
        "authheader",
        "clienttoken",
        "primarykey",
        "accountkey",
        "accesskey",
        "sharedsecret",
        "secretkey",
        "connectionkey",
        "subscriptionkey",
        "consumerkey",
        "signingkey",
        "encryptionkey",
        "symmetrickey",
        "sharedaccesssignature",
        "sharedaccesskey",
        "signature",
        "token",
        "trackingtoken",
        "trackingtoken",
    )
    false_positive_names = {
        "sas",
        "sig",
        "sasl",
        "secretary",
        "secretariat",
        "tokenization",
        "assignment",
        "assignee",
        "design",
    }
    generic_key_names = {
        "key",
        "generickey",
        "clientkey",
        "masterkey",
        "databasekey",
        "storagekey",
        "servicekey",
        "sessionkey",
        "hmac",
    }
    if compact in false_positive_names:
        return False
    if compact in generic_key_names:
        return True
    prefixes = (
        "password",
        "passwd",
        "secret",
        "apikey",
        "privatekey",
        "accesstoken",
        "refreshtoken",
        "bearertoken",
        "oauth",
        "authorization",
        "credential",
        "authtoken",
        "authheader",
        "clienttoken",
        "primarykey",
        "accountkey",
        "accesskey",
        "sharedsecret",
        "secretkey",
        "connectionkey",
        "subscriptionkey",
        "consumerkey",
        "signingkey",
        "encryptionkey",
        "symmetrickey",
        "sharedaccesssignature",
        "sharedaccesskey",
        "signature",
        "sastoken",
        "signtoken",
    )
    return (
        compact in markers
        or any(compact.endswith(marker) for marker in markers)
        or compact.startswith(prefixes)
    )


def _redact_sensitive_text(value: str) -> str:
    value = XML_CREDENTIAL_PATTERN.sub("[REDACTED]", value)
    value = XML_CREDENTIAL_ATTRIBUTE_PATTERN.sub("[REDACTED]", value)
    value = HTML_CREDENTIAL_ATTRIBUTE_PATTERN.sub("[REDACTED]", value)

    def replace_structured_tag(match: re.Match[str]) -> str:
        tag = match.group(0)
        name_match = re.match(r"<\s*/?\s*([A-Za-z][A-Za-z0-9:_-]*)", tag)
        tag_name = name_match.group(1) if name_match else ""
        if _is_secret_key(tag_name):
            return "[REDACTED]"
        for attribute_match in re.finditer(
            r"(?:name|id|type|autocomplete|class)\s*=\s*[\"']([^\"']+)[\"']",
            tag,
            re.IGNORECASE,
        ):
            attribute_value = attribute_match.group(1)
            if _is_secret_key(attribute_value):
                return "[REDACTED]"
        for attribute_match in re.finditer(
            r"([A-Za-z][A-Za-z0-9_-]*)\s*=\s*[\"'][^\"']*[\"']",
            tag,
            re.IGNORECASE,
        ):
            attribute_name = attribute_match.group(1)
            if _is_secret_key(attribute_name):
                return "[REDACTED]"
        return tag

    value = STRUCTURED_TAG_PATTERN.sub(replace_structured_tag, value)
    value = PRIVATE_KEY_PATTERN.sub("[REDACTED]", value)
    value = BEARER_VALUE_PATTERN.sub("[REDACTED]", value)
    value = JWT_PATTERN.sub("[REDACTED]", value)
    value = AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", value)
    value = GITHUB_TOKEN_PATTERN.sub("[REDACTED]", value)
    value = MASKED_SECRET_PATTERN.sub("[REDACTED]", value)

    def replace_assignment(match: re.Match[str]) -> str:
        if _is_secret_key(match.group("name").strip("\"'")):
            return "[REDACTED]"
        return match.group(0)

    value = CREDENTIAL_ASSIGNMENT_PATTERN.sub(replace_assignment, value)
    value = EMAIL_PATTERN.sub("[REDACTED]", value)
    value = EMAIL_IN_FILENAME_PATTERN.sub("[REDACTED]", value)
    value = EMAIL_IN_FILENAME_PATTERN.sub("[REDACTED]", value)
    value = US_PHONE_PATTERN.sub("[REDACTED]", value)
    value = INTERNATIONAL_PHONE_PATTERN.sub("[REDACTED]", value)
    value = IPV4_PATTERN.sub("[REDACTED]", value)
    value = SSN_PATTERN.sub("[REDACTED_SSN]", value)
    value = LIVE_URL_PATTERN.sub("[REDACTED_URL]", value)
    value = CONTROL_JSON_PATTERN.sub("", value)
    return value


def _sanitize_sensitive_object(value: object) -> object:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, child in value.items():
            key_text = _redact_sensitive_text(str(key))
            compact_key = _compact_key(key_text)
            if compact_key in FORBIDDEN_CONTROL_FIELDS:
                continue
            if compact_key in {
                "ledgersha256",
                "ledgerhash",
                "sha256",
                "file_hashes",
                "filehashes",
            }:
                if compact_key in {"file_hashes", "filehashes", "sha256"} and isinstance(
                    child, dict
                ):
                    result[key_text] = {
                        str(hash_name): (
                            str(hash_value).lower()
                            if isinstance(hash_value, str)
                            and SHA256_PATTERN.fullmatch(str(hash_value).strip())
                            else "[REDACTED]"
                        )
                        for hash_name, hash_value in child.items()
                    }
                elif isinstance(child, str) and SHA256_PATTERN.fullmatch(child.strip()):
                    result[key_text] = child.strip().lower()
                elif isinstance(child, list):
                    result[key_text] = [
                        (
                            item.strip().lower()
                            if isinstance(item, str) and SHA256_PATTERN.fullmatch(item.strip())
                            else "[REDACTED]"
                        )
                        for item in child
                    ]
                else:
                    result[key_text] = "[REDACTED]"
                continue
            if compact_key in {"signature", "authenticity"}:
                if isinstance(child, str) and SHA256_PATTERN.fullmatch(child.strip()):
                    result[key_text] = child.strip().lower()
                elif isinstance(child, dict):
                    result[key_text] = _sanitize_sensitive_object(child)
                else:
                    result[key_text] = "[REDACTED]"
                continue
            if compact_key == "authorization" and isinstance(child, dict):
                result[key_text] = _sanitize_sensitive_object(child)
            elif _is_secret_key(key_text):
                result[key_text] = "[REDACTED]"
            else:
                result[key_text] = _sanitize_sensitive_object(child)
        return result
    if isinstance(value, list):
        return [_sanitize_sensitive_object(child) for child in value]
    if isinstance(value, str):
        return _redact_sensitive_text(value)
    return value


def _sanitize_payload_text(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            pass
        else:
            sanitized = _sanitize_sensitive_object(parsed)
            return json.dumps(
                sanitized,
                indent=None,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            )

    lines = text.splitlines()
    nonempty = [line for line in lines if line.strip()]
    if nonempty and all(line.lstrip().startswith("{") for line in nonempty):
        sanitized_lines: list[str] = []
        try:
            for line in nonempty:
                parsed = json.loads(line)
                sanitized = _sanitize_sensitive_object(parsed)
                sanitized_lines.append(
                    json.dumps(
                        sanitized,
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    )
                )
        except json.JSONDecodeError:
            pass
        else:
            return "\n".join(sanitized_lines) + ("\n" if text.endswith("\n") else "")

        decoder = json.JSONDecoder()
        for start_character in ("{", "["):
            start = text.find(start_character)
            if start < 0:
                continue
            try:
                parsed, end = decoder.raw_decode(text[start:])
            except json.JSONDecodeError:
                continue
            sanitized = _sanitize_sensitive_object(parsed)
            if isinstance(sanitized, (dict, list)):
                replacement = json.dumps(
                    sanitized,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
                text = text[:start] + replacement + text[start + end :]
                break

    return _redact_sensitive_text(text)


def sanitize_payload_bytes(name: str, data: bytes) -> bytes:
    """Deterministically redact PII and secret-shaped text in textual payload bytes."""
    if not isinstance(data, bytes):
        raise StateBundleError(f"State payload must be bytes: {name}")
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in {".xml", ".html", ".htm"}:
        raise StateBundleError(f"Structured XML/HTML state payload is prohibited: {name}")
    if suffix not in TEXT_SUFFIXES:
        raise StateBundleError(f"Binary or unsupported state-bundle payload is prohibited: {name}")
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            text = data.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise StateBundleError(f"State payload text encoding is invalid: {name}") from exc
        return _sanitize_payload_text(text).encode("utf-16")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StateBundleError(f"State payload text encoding is invalid UTF-8: {name}") from exc
    return _sanitize_payload_text(text).encode("utf-8")


def _sanitize_payload_name(name: str) -> str:
    return _safe_relative_name(_redact_sensitive_text(name)).as_posix()


def _contains_sensitive_text(text: str) -> bool:
    if (
        XML_CREDENTIAL_PATTERN.search(text)
        or XML_CREDENTIAL_ATTRIBUTE_PATTERN.search(text)
        or HTML_CREDENTIAL_ATTRIBUTE_PATTERN.search(text)
        or EMAIL_PATTERN.search(text)
        or US_PHONE_PATTERN.search(text)
        or INTERNATIONAL_PHONE_PATTERN.search(text)
        or IPV4_PATTERN.search(text)
        or SSN_PATTERN.search(text)
        or LIVE_URL_PATTERN.search(text)
        or BEARER_VALUE_PATTERN.search(text)
        or JWT_PATTERN.search(text)
        or AWS_ACCESS_KEY_PATTERN.search(text)
        or GITHUB_TOKEN_PATTERN.search(text)
        or PRIVATE_KEY_PATTERN.search(text)
        or MASKED_SECRET_PATTERN.search(text)
    ):
        return True
    for match in CREDENTIAL_ASSIGNMENT_PATTERN.finditer(text):
        name = match.group("name").strip("\"'")
        value = match.group("value").strip()
        if _compact_key(name) == "authorization" and value.startswith("{"):
            continue
        if _is_secret_key(name):
            return True
    return False


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_signing_key(
    signing_key: str | bytes | None,
    signing_key_env: str,
) -> bytes:
    raw = signing_key
    if raw is None:
        raw = os.environ.get(signing_key_env)
    if isinstance(raw, str):
        key = raw.encode("utf-8")
    elif isinstance(raw, bytes):
        key = raw
    else:
        key = b""
    if len(key) < 32:
        raise StateBundleError(f"Signing key must be at least 32 bytes; set {signing_key_env}")
    return key


def _authenticity_signature(
    manifest: Mapping[str, object],
    ledger_sha256: str,
    signing_key: bytes,
) -> str:
    scope = {str(key): value for key, value in manifest.items() if str(key) != "authenticity"}
    scope["ledger_sha256"] = ledger_sha256
    canonical = json.dumps(
        scope,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(signing_key, canonical, hashlib.sha256).hexdigest()


def _safe_relative_name(name: str) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise StateBundleError(f"Unsafe state-bundle entry name: {name!r}")
    if name.startswith("/") or name.startswith("//"):
        raise StateBundleError(f"Absolute state-bundle entry name: {name}")
    if len(name) >= 2 and name[1] == ":":
        raise StateBundleError(f"Absolute state-bundle entry name: {name}")
    posix = PurePosixPath(name)
    if posix.is_absolute() or ".." in posix.parts:
        raise StateBundleError(f"Unsafe state-bundle entry path: {name}")
    if posix.as_posix() != name.rstrip("/"):
        raise StateBundleError(f"Non-canonical state-bundle entry name: {name}")
    return posix


def _require_catalog_path(raw: str | Path, *, field: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    resolved = path.resolve()
    try:
        resolved.relative_to(CATALOG_ROOT.resolve())
    except ValueError as exc:
        raise StateBundleError(
            f"{field} must resolve beneath custom-m365-copilot-agent/: {resolved}"
        ) from exc
    return resolved


def _normalize_role_mapping(
    file_roles: Mapping[str, object] | Iterable[str] | None,
) -> dict[str, str]:
    if file_roles is None:
        return {}

    def normalize_role(raw_role: object) -> str:
        role = str(raw_role or "artifact").strip() or "artifact"
        if len(role) > 64:
            raise StateBundleError("State file role exceeds 64 characters")
        if "\n" in role or "\r" in role or "\x00" in role:
            raise StateBundleError("State file role contains prohibited control characters")
        if _contains_sensitive_text(role):
            raise StateBundleError("State file role contains PII or secret-shaped text")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. /-]*", role):
            raise StateBundleError("State file role contains prohibited characters")
        return role

    if isinstance(file_roles, Mapping):
        normalized: dict[str, str] = {}
        for raw_name, raw_role in file_roles.items():
            name = _safe_relative_name(str(raw_name)).as_posix()
            if isinstance(raw_role, Mapping):
                role = raw_role.get("role")
            else:
                role = raw_role
            normalized[name] = normalize_role(role)
        return dict(sorted(normalized.items()))
    normalized_list: dict[str, str] = {}
    for item in file_roles:
        text = str(item)
        if "=" in text:
            raw_name, role = text.split("=", 1)
        else:
            raw_name, role = text, "artifact"
        name = _safe_relative_name(raw_name.strip()).as_posix()
        normalized_list[name] = normalize_role(role)
    return dict(sorted(normalized_list.items()))


def _normalize_strings(values: Iterable[str] | None) -> list[str]:
    return [str(value).strip() for value in (values or []) if str(value).strip()]


def build_state_manifest(
    objective: str,
    file_roles: Mapping[str, object] | Iterable[str] | None = None,
    *,
    file_hashes: Mapping[str, str] | None = None,
    files: Mapping[str, bytes] | None = None,
    iteration: int = 1,
    completed_steps: Iterable[str] | None = None,
    pending_queue: Iterable[str] | None = None,
    constraints: Mapping[str, object] | None = None,
    ledger_sha256: str | None = None,
    created_at: str | None = FIXED_TIMESTAMP,
) -> dict[str, object]:
    """Build a neutral `.state/` manifest and canonicalize its required fields."""

    objective_text = str(objective).strip()
    if not objective_text:
        raise StateBundleError("objective must be non-empty")
    if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 1:
        raise StateBundleError("iteration must be a positive integer")

    normalized_roles = _normalize_role_mapping(file_roles)
    normalized_hashes: dict[str, str] = {}
    if file_hashes:
        for raw_name, raw_hash in file_hashes.items():
            name = _safe_relative_name(str(raw_name)).as_posix()
            digest = str(raw_hash).strip().lower()
            if len(digest) != 64:
                raise StateBundleError(f"Invalid SHA-256 for {name}")
            try:
                int(digest, 16)
            except ValueError as exc:
                raise StateBundleError(f"Invalid SHA-256 for {name}") from exc
            normalized_hashes[name] = digest
    if files:
        for raw_name, data in files.items():
            name = _safe_relative_name(str(raw_name)).as_posix()
            if not isinstance(data, bytes):
                raise StateBundleError(f"File payload must be bytes: {name}")
            normalized_hashes[name] = sha256_bytes(data)
            normalized_roles.setdefault(name, "artifact")

    default_constraints: dict[str, object] = {
        "checkpoint_seconds": 220,
        "network": False,
        "package_install": False,
        "execute_untrusted_archives": False,
        "bootstrap_execution": "none",
    }
    if constraints:
        default_constraints.update(dict(constraints))
    checkpoint = default_constraints.get("checkpoint_seconds")
    if (
        isinstance(checkpoint, bool)
        or not isinstance(checkpoint, int)
        or checkpoint < 0
        or checkpoint > 220
    ):
        raise StateBundleError("checkpoint_seconds must be an integer between 0 and 220")

    manifest: dict[str, object] = {
        "schema_version": 1,
        "created_at": created_at or FIXED_TIMESTAMP,
        "iteration": iteration,
        "objective": objective_text,
        "completed_steps": _normalize_strings(completed_steps),
        "pending_queue": _normalize_strings(pending_queue),
        "file_roles": dict(sorted(normalized_roles.items())),
        "file_hashes": dict(sorted(normalized_hashes.items())),
        "sha256": dict(sorted(normalized_hashes.items())),
        "constraints": dict(sorted(default_constraints.items())),
        "ledger": LEDGER_NAME,
    }
    if ledger_sha256:
        digest = str(ledger_sha256).strip().lower()
        if len(digest) != 64:
            raise StateBundleError("Invalid ledger SHA-256")
        try:
            int(digest, 16)
        except ValueError as exc:
            raise StateBundleError("Invalid ledger SHA-256") from exc
        manifest["ledger_sha256"] = digest
    return manifest


def append_ledger_entry(
    ledger_path: str | Path,
    event: str,
    details: Mapping[str, object] | None = None,
    *,
    iteration: int | None = None,
    timestamp: str | None = None,
) -> dict[str, object]:
    """Append one JSON line to an execution ledger without rewriting existing data."""

    event_text = str(event).strip()
    if not event_text:
        raise StateBundleError("ledger event must be non-empty")
    path = Path(ledger_path).expanduser()
    if path.is_dir():
        if path.name == STATE_DIR:
            path = path / "ledger.jsonl"
        else:
            path = path / LEDGER_NAME
    elif path.suffix == "" and not path.name.endswith(".jsonl"):
        if path.name == STATE_DIR:
            path = path / "ledger.jsonl"
        else:
            path = path / LEDGER_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    entry: dict[str, object] = {
        "event": event_text,
        "timestamp": timestamp or utc_now(),
    }
    if iteration is not None:
        if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 1:
            raise StateBundleError("ledger iteration must be a positive integer")
        entry["iteration"] = iteration
    if details:
        entry["details"] = dict(sorted(details.items()))
    sanitized_entry = _sanitize_sensitive_object(entry)
    if not isinstance(sanitized_entry, dict):
        raise StateBundleError("Sanitized ledger entry must remain a JSON object")
    line = json.dumps(sanitized_entry, sort_keys=True, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        try:
            import os

            os.fsync(handle.fileno())
        except OSError:
            # Fsync is a best-effort durability signal; ledger append already
            # completed and must remain non-fatal across restricted hosts.
            pass
    return sanitized_entry


append_execution_ledger = append_ledger_entry


def read_ledger(ledger_path: str | Path) -> list[dict[str, object]]:
    path = Path(ledger_path).expanduser()
    if path.is_dir():
        if path.name == STATE_DIR:
            path = path / "ledger.jsonl"
        else:
            path = path / LEDGER_NAME
    if not path.is_file():
        return []
    entries: list[dict[str, object]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise StateBundleError(f"Invalid JSONL ledger line {line_number}: {exc}") from exc
            if not isinstance(value, dict):
                raise StateBundleError(f"Ledger line {line_number} must be a JSON object")
            entries.append(value)
    return entries


def _collect_directory_payload(
    source_dir: Path,
    output_path: Path | None = None,
) -> dict[str, bytes]:
    payload: dict[str, bytes] = {}
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise StateBundleError(
                f"Symlinks are prohibited in state payload: "
                f"{path.relative_to(source_dir).as_posix()}"
            )
        relative = path.relative_to(source_dir)
        if relative.parts and relative.parts[0] in SOURCE_ONLY_DIRS:
            continue
        if any(part in SOURCE_ONLY_DIRS for part in relative.parts):
            continue
        if relative.parts and relative.parts[0] == STATE_DIR:
            continue
        if relative.suffix.lower() in SOURCE_ONLY_SUFFIXES:
            continue
        if output_path is not None:
            try:
                if path.resolve() == output_path.resolve():
                    continue
            except OSError:
                # A path-resolution failure is non-fatal for payload collection;
                # the normal file read below remains the definitive check.
                pass
        data = path.read_bytes()
        name = _sanitize_payload_name(relative.as_posix())
        if len(data) > MAX_STATE_FILE_BYTES:
            raise StateBundleError(
                f"State payload file exceeds "
                f"{MAX_STATE_FILE_BYTES // (1024 * 1024)} MB: "
                f"{name}"
            )
        data = sanitize_payload_bytes(name, data)
        if name in payload:
            raise StateBundleError(f"Duplicate state payload entry after PII normalization: {name}")
        payload[name] = data
    if len(payload) > MAX_STATE_FILES:
        raise StateBundleError(f"State payload exceeds {MAX_STATE_FILES} files")
    total = sum(len(data) for data in payload.values())
    if total > MAX_STATE_BUNDLE_BYTES:
        raise StateBundleError(
            f"State payload exceeds " f"{MAX_STATE_BUNDLE_BYTES // (1024 * 1024)} MB"
        )
    return payload


def _normalize_payload_mapping(
    source: Mapping[str, bytes],
) -> dict[str, bytes]:
    payload: dict[str, bytes] = {}
    for raw_name, data in source.items():
        name = _sanitize_payload_name(str(raw_name))
        if name.startswith(f"{STATE_DIR}/"):
            continue
        if any(part in SOURCE_ONLY_DIRS for part in PurePosixPath(name).parts):
            raise StateBundleError(
                f"Source-control, cache, or source-only entry is prohibited: {name}"
            )
        if PurePosixPath(name).suffix.lower() in SOURCE_ONLY_SUFFIXES:
            raise StateBundleError(
                f"Source-only, temporary, or cache file suffix is prohibited: {name}"
            )
        if not isinstance(data, bytes):
            raise StateBundleError(f"State payload must be bytes: {name}")
        if len(data) > MAX_STATE_FILE_BYTES:
            raise StateBundleError(
                f"State payload file exceeds " f"{MAX_STATE_FILE_BYTES // (1024 * 1024)} MB: {name}"
            )
        data = sanitize_payload_bytes(name, data)
        if name in payload:
            raise StateBundleError(f"Duplicate state payload entry after PII normalization: {name}")
        payload[name] = data
    if len(payload) > MAX_STATE_FILES:
        raise StateBundleError(f"State payload exceeds {MAX_STATE_FILES} files")
    total = sum(len(data) for data in payload.values())
    if total > MAX_STATE_BUNDLE_BYTES:
        raise StateBundleError(
            f"State payload exceeds " f"{MAX_STATE_BUNDLE_BYTES // (1024 * 1024)} MB"
        )
    return dict(sorted(payload.items()))


def _write_deterministic_zip(
    output: Path,
    staged: Mapping[str, bytes],
) -> dict[str, object]:
    output.parent.mkdir(parents=True, exist_ok=True)
    sanitized_staged: dict[str, bytes] = {}
    for raw_name, data in staged.items():
        name = _sanitize_payload_name(str(raw_name))
        try:
            if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
                text = data.decode("utf-16")
            else:
                text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StateBundleError(f"State payload text encoding is invalid UTF-8: {name}") from exc
        if text and name != MANIFEST_NAME and _contains_sensitive_text(text):
            raise StateBundleError(
                f"Sensitive PII or secret-shaped text remains in state payload: {name}"
            )
        if name in sanitized_staged:
            raise StateBundleError(f"Duplicate state payload entry after PII normalization: {name}")
        sanitized_staged[name] = data
    names = list(sorted(sanitized_staged))
    if len(names) != len(set(names)):
        raise StateBundleError("Duplicate state-bundle entries detected")
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name in names:
            _safe_relative_name(name)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o100644) << 16
            archive.writestr(info, sanitized_staged[name])
    if output.stat().st_size > MAX_STATE_BUNDLE_BYTES:
        raise StateBundleError(
            f"State bundle exceeds " f"{MAX_STATE_BUNDLE_BYTES // (1024 * 1024)} MB"
        )
    return {
        "output": str(output),
        "entries": len(names),
        "size": output.stat().st_size,
        "sha256": sha256_file(output),
    }


def export_state_bundle(
    source: str | Path | Mapping[str, bytes],
    output: str | Path,
    objective: str,
    *,
    iteration: int = 1,
    completed_steps: Iterable[str] | None = None,
    pending_queue: Iterable[str] | None = None,
    file_roles: Mapping[str, object] | Iterable[str] | None = None,
    constraints: Mapping[str, object] | None = None,
    ledger_entries: Iterable[Mapping[str, object]] | None = None,
    timestamp: str | None = FIXED_TIMESTAMP,
    allow_overwrite: bool = False,
    signing_key: str | bytes | None = None,
    signing_key_env: str = "M365_STATE_SIGNING_KEY",
) -> dict[str, object]:
    """Export a deterministic, integrity-checked `.zip` state bundle."""

    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()
    if output_path.exists() and not allow_overwrite:
        raise StateBundleError(
            f"State bundle already exists: {output_path}; "
            "use allow_overwrite=True only after explicit confirmation"
        )
    resolved_signing_key = _resolve_signing_key(signing_key, signing_key_env)
    objective_text = _redact_sensitive_text(str(objective).strip())
    completed_steps_safe = [
        _redact_sensitive_text(str(step).strip())
        for step in (completed_steps or [])
        if str(step).strip()
    ]
    pending_queue_safe = [
        _redact_sensitive_text(str(step).strip())
        for step in (pending_queue or [])
        if str(step).strip()
    ]

    if isinstance(source, Mapping):
        payload = _normalize_payload_mapping(source)
        existing_ledger = source.get(LEDGER_NAME)
        if not isinstance(existing_ledger, bytes):
            existing_ledger = None
    else:
        source_dir = Path(source).expanduser()
        if not source_dir.is_absolute():
            source_dir = Path.cwd() / source_dir
        source_dir = source_dir.resolve()
        if not source_dir.is_dir():
            raise StateBundleError(f"State source directory not found: {source_dir}")
        payload = _collect_directory_payload(source_dir, output_path)
        ledger_path = source_dir / LEDGER_NAME
        existing_ledger = ledger_path.read_bytes() if ledger_path.is_file() else None

    ledger_lines: list[str] = []
    if existing_ledger:
        try:
            existing_text = existing_ledger.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StateBundleError("Existing ledger must be UTF-8") from exc
        for line_number, line in enumerate(existing_text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise StateBundleError(
                    f"Invalid existing ledger line {line_number}: {exc}"
                ) from exc
            if not isinstance(value, dict):
                raise StateBundleError(f"Existing ledger line {line_number} must be a JSON object")
            sanitized_value = _sanitize_sensitive_object(value)
            if not isinstance(sanitized_value, dict):
                raise StateBundleError(
                    f"Existing ledger line {line_number} must remain a JSON object"
                )
            ledger_lines.append(json.dumps(sanitized_value, sort_keys=True, separators=(",", ":")))

    ledger_lines.append(
        json.dumps(
            {
                "event": "state_bundle_export",
                "iteration": iteration,
                "objective": objective_text,
                "timestamp": timestamp or FIXED_TIMESTAMP,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    for supplied in ledger_entries or []:
        if not isinstance(supplied, Mapping):
            raise StateBundleError("Ledger entries must be JSON objects")
        entry = dict(supplied)
        entry.setdefault("timestamp", timestamp or FIXED_TIMESTAMP)
        event = str(entry.get("event", "")).strip()
        if not event:
            raise StateBundleError("Supplied ledger entry is missing event")
        sanitized_entry = _sanitize_sensitive_object(entry)
        if not isinstance(sanitized_entry, dict):
            raise StateBundleError("Sanitized ledger entry must remain a JSON object")
        ledger_lines.append(json.dumps(sanitized_entry, sort_keys=True, separators=(",", ":")))
    ledger_data = ("\n".join(ledger_lines) + "\n").encode("utf-8")
    ledger_data = sanitize_payload_bytes(LEDGER_NAME, ledger_data)

    normalized_roles = _normalize_role_mapping(file_roles)
    for name in payload:
        normalized_roles.setdefault(name, "artifact")
    sanitized_constraints: dict[str, object] | None = None
    if isinstance(constraints, Mapping):
        sanitized_constraints_value = _sanitize_sensitive_object(dict(constraints))
        if isinstance(sanitized_constraints_value, dict):
            sanitized_constraints = cast(dict[str, object], sanitized_constraints_value)
    manifest = build_state_manifest(
        objective_text,
        normalized_roles,
        files=payload,
        iteration=iteration,
        completed_steps=completed_steps_safe,
        pending_queue=pending_queue_safe,
        constraints=sanitized_constraints,
        ledger_sha256=sha256_bytes(ledger_data),
        created_at=timestamp or FIXED_TIMESTAMP,
    )
    ledger_digest = str(manifest["ledger_sha256"])
    manifest["authenticity"] = {
        "scheme": "hmac-sha256",
        "scope": "m365-state-bundle-v1",
        "signature": _authenticity_signature(
            manifest,
            ledger_digest,
            resolved_signing_key,
        ),
    }
    manifest_data = (
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")

    staged = dict(payload)
    staged[MANIFEST_NAME] = manifest_data
    staged[LEDGER_NAME] = ledger_data
    result = _write_deterministic_zip(output_path, staged)
    try:
        exported_entries = read_safe_state_zip(output_path)
        _verify_state_entries(
            exported_entries,
            output_path,
            signing_key=resolved_signing_key,
        )
    except StateBundleError:
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    result["manifest"] = manifest
    result["source"] = (
        str(Path(source).resolve()) if not isinstance(source, Mapping) else "<mapping>"
    )
    return result


create_state_bundle = export_state_bundle


def read_safe_state_zip(path: str | Path) -> dict[str, bytes]:
    """Read a state bundle with structural and integrity checks."""

    zip_path = Path(path).expanduser()
    if not zip_path.is_absolute():
        zip_path = Path.cwd() / zip_path
    zip_path = zip_path.resolve()
    if not zip_path.is_file():
        raise StateBundleError(f"State bundle not found: {zip_path}")
    if zip_path.stat().st_size > MAX_STATE_BUNDLE_BYTES:
        raise StateBundleError(
            f"State bundle exceeds " f"{MAX_STATE_BUNDLE_BYTES // (1024 * 1024)} MB"
        )

    entries: dict[str, bytes] = {}
    normalized_names: set[str] = set()
    total_size = 0
    actual_total = 0
    with zipfile.ZipFile(zip_path, "r") as archive:
        if len(archive.infolist()) > MAX_STATE_FILES + 2:
            raise StateBundleError(f"State bundle exceeds {MAX_STATE_FILES + 2} entries")
        for info in archive.infolist():
            name = info.filename
            posix = _safe_relative_name(name)
            normalized = posix.as_posix()
            if normalized in normalized_names:
                raise StateBundleError(f"Duplicate state-bundle entry: {normalized}")
            normalized_names.add(normalized)
            if info.flag_bits & 0x1:
                raise StateBundleError(f"Encrypted state-bundle entries are prohibited: {name}")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise StateBundleError(f"Symbolic-link state-bundle entries are prohibited: {name}")
            if mode and stat.S_ISCHR(mode):
                raise StateBundleError(f"Character-device entries are prohibited: {name}")
            if mode and stat.S_ISBLK(mode):
                raise StateBundleError(f"Block-device entries are prohibited: {name}")
            if mode and stat.S_ISFIFO(mode):
                raise StateBundleError(f"FIFO entries are prohibited: {name}")
            if info.is_dir():
                raise StateBundleError(f"Directory entries are prohibited in state bundles: {name}")
            if (
                normalized in {"Thumbs.db", ".DS_Store"}
                or any(part in SOURCE_ONLY_DIRS for part in posix.parts)
                or posix.suffix.lower() in SOURCE_ONLY_SUFFIXES
            ):
                raise StateBundleError(
                    f"Source-control, cache, or source-only entry is prohibited: {normalized}"
                )
            if posix.suffix.lower() not in TEXT_SUFFIXES:
                raise StateBundleError(
                    f"Binary or unsupported state-bundle payload is prohibited: {normalized}"
                )
            if normalized.startswith(f"{STATE_DIR}/") and normalized not in {
                MANIFEST_NAME,
                LEDGER_NAME,
            }:
                raise StateBundleError(
                    f"Unexpected state-control entry is prohibited: {normalized}"
                )
            if info.file_size > MAX_STATE_FILE_BYTES:
                raise StateBundleError(
                    f"State-bundle entry exceeds "
                    f"{MAX_STATE_FILE_BYTES // (1024 * 1024)} MB: {name}"
                )
            total_size += info.file_size
            if total_size > MAX_STATE_BUNDLE_BYTES:
                raise StateBundleError(
                    f"State bundle exceeds " f"{MAX_STATE_BUNDLE_BYTES // (1024 * 1024)} MB"
                )
            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise StateBundleError(
                    f"Cannot safely read state-bundle entry {name}: {exc}"
                ) from exc
            if len(data) > MAX_STATE_FILE_BYTES:
                raise StateBundleError(
                    f"State-bundle entry exceeds "
                    f"{MAX_STATE_FILE_BYTES // (1024 * 1024)} MB: {name}"
                )
            actual_total += len(data)
            if actual_total > MAX_STATE_BUNDLE_BYTES:
                raise StateBundleError(
                    f"State bundle exceeds "
                    f"{MAX_STATE_BUNDLE_BYTES // (1024 * 1024)} MB "
                    "after decompression"
                )
            entries[normalized] = data
        try:
            bad_member = archive.testzip()
        except zipfile.BadZipFile as exc:
            raise StateBundleError(f"Bad state bundle: {exc}") from exc
        if bad_member:
            raise StateBundleError(f"State-bundle CRC check failed for entry: {bad_member}")
    return entries


def _validate_manifest(manifest: object) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise StateBundleError("State manifest root must be a JSON object")
    manifest_typed = cast(dict[str, Any], manifest)
    required = (
        "iteration",
        "objective",
        "completed_steps",
        "pending_queue",
        "file_roles",
        "file_hashes",
        "constraints",
    )
    missing = [key for key in required if key not in manifest]
    if missing:
        raise StateBundleError("State manifest is missing required fields: " + ", ".join(missing))
    iteration = manifest["iteration"]
    if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 1:
        raise StateBundleError("State manifest iteration must be a positive integer")
    if not isinstance(manifest["objective"], str) or not manifest["objective"].strip():
        raise StateBundleError("State manifest objective must be non-empty")
    for key in ("completed_steps", "pending_queue"):
        if not isinstance(manifest[key], list):
            raise StateBundleError(f"State manifest {key} must be a list")
    if not isinstance(manifest["file_roles"], dict):
        raise StateBundleError("State manifest file_roles must be an object")
    if not isinstance(manifest["constraints"], dict):
        raise StateBundleError("State manifest constraints must be an object")
    constraints = manifest["constraints"]
    required_constraints = {
        "checkpoint_seconds",
        "network",
        "package_install",
        "execute_untrusted_archives",
        "bootstrap_execution",
    }
    missing_constraints = sorted(required_constraints - set(constraints))
    extra_constraints = sorted(set(constraints) - required_constraints)
    if missing_constraints:
        raise StateBundleError(
            "State manifest missing required constraints: " + ", ".join(missing_constraints)
        )
    if extra_constraints:
        raise StateBundleError(
            "State manifest has undeclared constraints: " + ", ".join(extra_constraints)
        )
    checkpoint = constraints.get("checkpoint_seconds")
    if isinstance(checkpoint, bool) or not isinstance(checkpoint, int):
        raise StateBundleError("State manifest checkpoint_seconds must be an integer")
    if checkpoint < 0 or checkpoint > 220:
        raise StateBundleError("State manifest checkpoint_seconds must be between 0 and 220")
    for key in ("network", "package_install", "execute_untrusted_archives"):
        if constraints.get(key) is not False:
            raise StateBundleError(f"State manifest constraint must be false: {key}")
    if constraints.get("bootstrap_execution") != "none":
        raise StateBundleError("State manifest bootstrap_execution must be exactly 'none'")
    hashes = manifest["file_hashes"]
    if not isinstance(hashes, dict):
        raise StateBundleError("State manifest file_hashes must be an object")
    for raw_name, raw_hash in hashes.items():
        name = _safe_relative_name(str(raw_name)).as_posix()
        digest = str(raw_hash).strip().lower()
        if len(digest) != 64:
            raise StateBundleError(f"Invalid SHA-256 for manifest file: {name}")
        try:
            int(digest, 16)
        except ValueError as exc:
            raise StateBundleError(f"Invalid SHA-256 for manifest file: {name}") from exc
    roles = manifest["file_roles"]
    for raw_name in roles:
        _safe_relative_name(str(raw_name))
    if "sha256" in manifest:
        alias = manifest["sha256"]
        if not isinstance(alias, dict) or alias != hashes:
            raise StateBundleError("State manifest sha256 alias does not match file_hashes")
    if "ledger_sha256" in manifest:
        ledger_digest = manifest["ledger_sha256"]
        if not isinstance(ledger_digest, str) or len(ledger_digest) != 64:
            raise StateBundleError("State manifest ledger_sha256 must be a SHA-256 digest")
    authenticity = manifest.get("authenticity")
    if not isinstance(authenticity, dict):
        raise StateBundleError("State manifest is missing authenticity metadata")
    if authenticity.get("scheme") != "hmac-sha256":
        raise StateBundleError("State manifest authenticity scheme must be hmac-sha256")
    if authenticity.get("scope") != "m365-state-bundle-v1":
        raise StateBundleError("State manifest authenticity scope mismatch")
    signature = authenticity.get("signature")
    if not isinstance(signature, str) or len(signature) != 64:
        raise StateBundleError("State manifest authenticity signature is invalid")
    try:
        int(signature, 16)
    except ValueError as exc:
        raise StateBundleError("State manifest authenticity signature is invalid") from exc
    return manifest_typed


def _verify_state_entries(
    entries: dict[str, bytes],
    bundle: str | Path,
    signing_key: bytes | None = None,
    signing_key_env: str = "M365_STATE_SIGNING_KEY",
) -> dict[str, object]:
    """Verify already-read state-bundle entries once."""

    manifest_data = entries.get(MANIFEST_NAME)
    if manifest_data is None:
        raise StateBundleError(f"State bundle is missing {MANIFEST_NAME}")
    try:
        manifest = json.loads(manifest_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StateBundleError(f"Invalid state manifest JSON: {exc}") from exc
    manifest = _validate_manifest(manifest)

    hashes = manifest["file_hashes"]
    payload_names = sorted(name for name in entries if not name.startswith(f"{STATE_DIR}/"))
    if set(payload_names) != set(hashes):
        missing = sorted(set(hashes) - set(payload_names))
        extra = sorted(set(payload_names) - set(hashes))
        details: list[str] = []
        if missing:
            details.append("missing payload entries: " + ", ".join(missing))
        if extra:
            details.append("undeclared payload entries: " + ", ".join(extra))
        raise StateBundleError(
            "State manifest payload does not match bundle (" + "; ".join(details) + ")"
        )
    roles = manifest["file_roles"]
    if set(str(name) for name in roles) != set(payload_names):
        raise StateBundleError("State manifest file_roles does not match declared payload entries")
    for name in payload_names:
        actual = sha256_bytes(entries[name])
        expected = str(hashes[name]).strip().lower()
        if actual != expected:
            raise StateBundleError(f"SHA-256 mismatch for state payload: {name}")

    ledger_entries: list[dict[str, object]] = []
    ledger_data = entries.get(LEDGER_NAME)
    if ledger_data is None:
        raise StateBundleError(f"State bundle is missing {LEDGER_NAME}")
    ledger_digest = manifest.get("ledger_sha256")
    if not isinstance(ledger_digest, str) or len(ledger_digest) != 64:
        raise StateBundleError("State manifest is missing ledger SHA-256")
    if sha256_bytes(ledger_data) != str(ledger_digest).strip().lower():
        raise StateBundleError("Ledger SHA-256 mismatch")
    if ledger_data is not None:
        try:
            ledger_text = ledger_data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StateBundleError("Ledger must be UTF-8") from exc
        for line_number, line in enumerate(ledger_text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                ledger_entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise StateBundleError(f"Invalid ledger JSONL line {line_number}: {exc}") from exc
            if not isinstance(ledger_entry, dict):
                raise StateBundleError(f"Ledger JSONL line {line_number} must be a JSON object")
            if not str(ledger_entry.get("event") or "").strip():
                raise StateBundleError(f"Ledger JSONL line {line_number} is missing event")
            if not str(ledger_entry.get("timestamp") or "").strip():
                raise StateBundleError(f"Ledger JSONL line {line_number} is missing timestamp")
            ledger_entries.append(ledger_entry)

    resolved_signing_key = _resolve_signing_key(signing_key, signing_key_env)
    expected_signature = _authenticity_signature(
        manifest,
        str(ledger_digest).strip().lower(),
        resolved_signing_key,
    )
    actual_signature = str(manifest["authenticity"]["signature"]).strip().lower()
    if not hmac.compare_digest(actual_signature, expected_signature):
        raise StateBundleError("State manifest authenticity signature mismatch")

    return {
        "ok": True,
        "bundle": str(Path(bundle).resolve()),
        "manifest": manifest,
        "ledger": ledger_entries,
        "files": payload_names,
    }


def verify_state_bundle(
    bundle: str | Path,
    signing_key: str | bytes | None = None,
    signing_key_env: str = "M365_STATE_SIGNING_KEY",
) -> dict[str, object]:
    """Verify a state bundle without extracting or executing any payload."""

    entries = read_safe_state_zip(bundle)
    resolved_signing_key = _resolve_signing_key(signing_key, signing_key_env)
    return _verify_state_entries(
        entries,
        bundle,
        signing_key=resolved_signing_key,
        signing_key_env=signing_key_env,
    )


is_valid_state_bundle = verify_state_bundle


def rehydrate_state_bundle(
    bundle: str | Path,
    destination: str | Path,
    signing_key: str | bytes | None = None,
    signing_key_env: str = "M365_STATE_SIGNING_KEY",
) -> dict[str, object]:
    """Verify and safely extract a state bundle without executing payloads."""

    entries = read_safe_state_zip(bundle)
    resolved_signing_key = _resolve_signing_key(signing_key, signing_key_env)
    verification = _verify_state_entries(
        entries,
        bundle,
        signing_key=resolved_signing_key,
        signing_key_env=signing_key_env,
    )
    destination_path = Path(destination).expanduser()
    if not destination_path.is_absolute():
        destination_path = Path.cwd() / destination_path
    current = destination_path
    while True:
        if current.is_symlink():
            raise StateBundleError(
                f"Rehydration destination path must not contain symbolic links: " f"{current}"
            )
        if current == current.parent:
            break
        current = current.parent
    destination_path = destination_path.resolve()
    if destination_path.exists() and not destination_path.is_dir():
        raise StateBundleError(f"Rehydration destination is not a directory: {destination_path}")
    if destination_path.exists() and any(destination_path.iterdir()):
        raise StateBundleError(f"Rehydration destination must be empty: {destination_path}")

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".state-rehydrate-",
        dir=destination_path.parent,
    ) as temporary:
        temporary_path = Path(temporary)
        for name in sorted(entries):
            posix = _safe_relative_name(name)
            target = temporary_path.joinpath(*posix.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(entries[name])
        if destination_path.exists():
            for path in sorted(temporary_path.rglob("*")):
                if not path.is_file():
                    continue
                relative = path.relative_to(temporary_path)
                target = destination_path / relative
                if target.is_symlink():
                    raise StateBundleError(
                        f"Rehydration destination changed to a symlink: {target}"
                    )
                if target.exists():
                    raise StateBundleError(
                        f"Rehydration destination changed after verification: {target}"
                    )
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
        else:
            Path(temporary).replace(destination_path)

    return {
        "ok": True,
        "destination": str(destination_path),
        "manifest": verification["manifest"],
        "ledger": verification["ledger"],
        "files": verification["files"],
        "executed_payload": False,
    }


rehydrate = rehydrate_state_bundle


def _append_cli(args: argparse.Namespace) -> dict[str, object]:
    details: dict[str, object] = {}
    if args.detail:
        try:
            parsed = json.loads(args.detail)
        except json.JSONDecodeError as exc:
            raise StateBundleError(f"Invalid ledger detail JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise StateBundleError("Ledger detail JSON must be an object")
        details = parsed
    entry = append_ledger_entry(
        args.ledger,
        args.event,
        details,
        iteration=args.iteration,
        timestamp=args.timestamp,
    )
    return {"ok": True, "ledger": str(Path(args.ledger).resolve()), "entry": entry}


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    export = subparsers.add_parser("export", help="Export a state bundle")
    export.add_argument("source", help="Source directory or mapping is CLI-directory-only")
    export.add_argument("output", help="Output .zip path")
    export.add_argument("--objective", default="Cross-session standalone M365 work")
    export.add_argument("--iteration", type=int, default=1)
    export.add_argument("--completed", action="append", default=[], metavar="STEP")
    export.add_argument("--pending", action="append", default=[], metavar="STEP")
    export.add_argument(
        "--file-role",
        action="append",
        default=[],
        metavar="RELATIVE_PATH=ROLE",
    )
    export.add_argument("--timestamp", default=FIXED_TIMESTAMP)
    export.add_argument(
        "--force-overwrite",
        "--confirm-overwrite",
        "--allow-overwrite",
        dest="allow_overwrite",
        action="store_true",
        help="Explicitly permit overwriting an existing state bundle",
    )
    export.add_argument(
        "--signing-key-env",
        default="M365_STATE_SIGNING_KEY",
        help="Environment variable containing the HMAC signing key",
    )
    export.add_argument("--json", action="store_true")

    rehydrate = subparsers.add_parser("rehydrate", help="Verify and rehydrate a bundle")
    rehydrate.add_argument("bundle")
    rehydrate.add_argument("destination")
    rehydrate.add_argument(
        "--signing-key-env",
        default="M365_STATE_SIGNING_KEY",
    )
    rehydrate.add_argument("--json", action="store_true")

    verify = subparsers.add_parser("verify", help="Verify a bundle without extraction")
    verify.add_argument("bundle")
    verify.add_argument(
        "--signing-key-env",
        default="M365_STATE_SIGNING_KEY",
    )
    verify.add_argument("--json", action="store_true")

    ledger = subparsers.add_parser("ledger-append", help="Append to a JSONL ledger")
    ledger.add_argument("ledger")
    ledger.add_argument("--event", required=True)
    ledger.add_argument("--iteration", type=int)
    ledger.add_argument("--timestamp")
    ledger.add_argument("--detail", help="Optional JSON object")
    ledger.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            _require_catalog_path(args.source, field="State source")
            _require_catalog_path(args.output, field="State bundle output")
            result = export_state_bundle(
                args.source,
                args.output,
                args.objective,
                iteration=args.iteration,
                completed_steps=args.completed,
                pending_queue=args.pending,
                file_roles=args.file_role,
                timestamp=args.timestamp,
                allow_overwrite=args.allow_overwrite,
                signing_key_env=args.signing_key_env,
            )
        elif args.command == "rehydrate":
            _require_catalog_path(args.bundle, field="State bundle")
            _require_catalog_path(args.destination, field="Rehydration destination")
            result = rehydrate_state_bundle(
                args.bundle,
                args.destination,
                signing_key_env=args.signing_key_env,
            )
        elif args.command == "verify":
            _require_catalog_path(args.bundle, field="State bundle")
            result = verify_state_bundle(
                args.bundle,
                signing_key_env=args.signing_key_env,
            )
        elif args.command == "ledger-append":
            _require_catalog_path(args.ledger, field="Ledger path")
            result = _append_cli(args)
        else:
            raise StateBundleError("Unknown state-bundle command")
    except (
        StateBundleError,
        OSError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
        ValueError,
    ) as exc:
        result = {"ok": False, "error": str(exc)}
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        if args.command == "export":
            print(
                f"Exported {result['output']} "
                f"({result['entries']} entries, {result['size']} bytes)"
            )
        elif args.command == "rehydrate":
            files = cast(list[str], result["files"])
            print(f"Rehydrated {result['destination']} " f"({len(files)} verified payload files)")
        elif args.command == "verify":
            print(f"Verified state bundle: {result['bundle']}")
        else:
            print(f"Appended ledger entry: {result['ledger']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
