#!/usr/bin/env python3
"""Safely reverse-engineer exported Power Automate WDL JSON packages."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

MAX_FILES = 350
MAX_INDIVIDUAL_SIZE = 25 * 1024 * 1024
MAX_TOTAL_SIZE = 128 * 1024 * 1024
MAX_ZIP_SIZE = 50 * 1024 * 1024

GUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-" r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
EMAIL_PATTERN = re.compile(
    r"(?<![\w.+%-])[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+"
    r"(?:\.[A-Za-z0-9-]+)*(?:\.[A-Za-z]{2,})(?![\w.-])",
    re.IGNORECASE,
)
US_PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+1[-.\s]?)?(?:\(?[2-9]\d{2}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"
)
PHONE_PATTERN = US_PHONE_PATTERN
IPV4_PATTERN = re.compile(
    r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}" r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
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
BEARER_VALUE_PATTERN = re.compile(r"(?i)\bbearer\s+(?:[A-Za-z0-9._~+/=-]+|\*{3,})")
MASKED_SECRET_PATTERN = re.compile(r"\*{3,}")
JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
GITHUB_TOKEN_PATTERN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
)
PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"
    r".*?"
    r"-----END (?:[A-Z0-9]+ )?PRIVATE KEY-----",
    re.DOTALL,
)
CONNECTION_KEY_PATTERN = re.compile(
    r"(?i)(?:connection[_-]?name(?:[_-]?reference)?|"
    r"connection[_-]?reference(?:[_-]?name)?|"
    r"connection[_-]?key)"
)
CONTAINER_TYPES = {
    "if",
    "switch",
    "foreach",
    "foreachloop",
    "applytoeach",
    "until",
    "dountil",
    "dowhile",
    "scope",
    "repeat",
}


class UnsafeArchiveError(ValueError):
    """Raised when a ZIP is unsafe or outside the supported limits."""


PackageSecurityError = UnsafeArchiveError


def _safe_relative_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise UnsafeArchiveError(f"Unsafe ZIP entry name: {name!r}")
    if name.startswith("/") or re.match(r"^[A-Za-z]:/", name):
        raise UnsafeArchiveError(f"Absolute ZIP entry name: {name}")
    posix = PurePosixPath(name.replace("\\", "/"))
    if posix.is_absolute() or ".." in posix.parts:
        raise UnsafeArchiveError(f"Unsafe ZIP entry path: {name}")
    return posix


def read_safe_zip(path: str | Path) -> dict[str, bytes]:
    """Read an archive entirely into memory after structural safety checks."""

    zip_path = Path(path).expanduser().resolve()
    if not zip_path.is_file():
        raise FileNotFoundError(f"ZIP not found: {zip_path}")
    if zip_path.stat().st_size > MAX_ZIP_SIZE:
        raise UnsafeArchiveError(
            f"ZIP exceeds the {MAX_ZIP_SIZE // (1024 * 1024)} MB archive limit"
        )

    entries: dict[str, bytes] = {}
    total_size = 0
    actual_total = 0
    file_count = 0

    with zipfile.ZipFile(zip_path, "r") as archive:
        infos = archive.infolist()
        normalized_names: set[str] = set()

        for info in infos:
            name = info.filename
            posix = _safe_relative_name(name)
            normalized = posix.as_posix()
            if normalized in normalized_names:
                raise UnsafeArchiveError(f"Duplicate normalized ZIP entry: {normalized}")
            normalized_names.add(normalized)

            if info.flag_bits & 0x1:
                raise UnsafeArchiveError(f"Encrypted ZIP entries are prohibited: {name}")

            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UnsafeArchiveError(f"Symbolic-link ZIP entries are prohibited: {name}")
            if mode and stat.S_ISCHR(mode):
                raise UnsafeArchiveError(f"Character-device ZIP entries are prohibited: {name}")
            if mode and stat.S_ISBLK(mode):
                raise UnsafeArchiveError(f"Block-device ZIP entries are prohibited: {name}")
            if mode and stat.S_ISFIFO(mode):
                raise UnsafeArchiveError(f"FIFO ZIP entries are prohibited: {name}")

            if info.is_dir():
                continue

            file_count += 1
            if file_count > MAX_FILES:
                raise UnsafeArchiveError(f"ZIP exceeds the {MAX_FILES}-file limit")
            if info.file_size > MAX_INDIVIDUAL_SIZE:
                raise UnsafeArchiveError(
                    f"ZIP entry exceeds " f"{MAX_INDIVIDUAL_SIZE // (1024 * 1024)} MB: {name}"
                )
            total_size += info.file_size
            if total_size > MAX_TOTAL_SIZE:
                raise UnsafeArchiveError("ZIP exceeds the 128 MB decompressed-size limit")

            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise UnsafeArchiveError(f"Cannot safely read ZIP entry {name}: {exc}") from exc
            if len(data) > MAX_INDIVIDUAL_SIZE:
                raise UnsafeArchiveError(
                    f"ZIP entry exceeds "
                    f"{MAX_INDIVIDUAL_SIZE // (1024 * 1024)} MB "
                    f"after decompression: {name}"
                )
            actual_total += len(data)
            if actual_total > MAX_TOTAL_SIZE:
                raise UnsafeArchiveError(
                    "ZIP exceeds the 128 MB decompressed-size limit " "after decompression"
                )
            entries[normalized] = data

        try:
            bad_member = archive.testzip()
        except zipfile.BadZipFile as exc:
            raise UnsafeArchiveError(f"Bad ZIP archive: {exc}") from exc
        if bad_member:
            raise UnsafeArchiveError(f"ZIP CRC check failed for entry: {bad_member}")

    return entries


def detect_zip_type(entries: Mapping[str, bytes]) -> str:
    """Detect solution, legacy, or loose ZIP layouts."""

    names = [name.lower() for name in entries]
    if any(re.search(r"(?:^|/)workflows/[^/]+\.json$", name) for name in names):
        return "solution_export"
    if any(
        re.search(r"(?:^|/)microsoft\.flow/flows/[^/]+/definition\.json$", name) for name in names
    ):
        return "legacy_package"
    return "loose_definition"


def _compact_key(key: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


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
        "key",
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
    if compact in false_positive_names:
        return False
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


def _redact_pii_string(value: str) -> str:
    """Redact email addresses, US-style phone numbers, and IPv4 addresses."""
    value = EMAIL_PATTERN.sub("[REDACTED]", value)
    value = US_PHONE_PATTERN.sub("[REDACTED]", value)
    value = IPV4_PATTERN.sub("[REDACTED]", value)
    return value


def _redact_string(value: str, identity_map: dict[str, str] | None = None) -> str:
    value = PRIVATE_KEY_PATTERN.sub("[REDACTED]", value)
    value = BEARER_VALUE_PATTERN.sub("[REDACTED]", value)
    value = MASKED_SECRET_PATTERN.sub("[REDACTED]", value)
    value = JWT_PATTERN.sub("[REDACTED]", value)
    value = AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", value)
    value = GITHUB_TOKEN_PATTERN.sub("[REDACTED]", value)
    value = _redact_pii_string(value)

    def replace_assignment(match: re.Match[str]) -> str:
        if _is_secret_key(match.group("name").strip("\"'")):
            return "[REDACTED]"
        return match.group(0)

    value = CREDENTIAL_ASSIGNMENT_PATTERN.sub(replace_assignment, value)
    value = URL_PATTERN.sub("[REDACTED_URL]", value)
    if GUID_PATTERN.search(value):
        if identity_map is None:
            value = GUID_PATTERN.sub("[REDACTED_ID]", value)
        else:

            def replace_guid(match: re.Match[str]) -> str:
                original = match.group(0).lower()
                if original not in identity_map:
                    identity_map[original] = f"[REDACTED_ID_{len(identity_map) + 1}]"
                return identity_map[original]

            value = GUID_PATTERN.sub(replace_guid, value)
    return value


def redact_secrets(value: object) -> object:
    """Return a redacted copy of a JSON-like value."""
    identity_map: dict[str, str] = {}
    return _redact_secrets(value, identity_map)


def redact_pii(value: object) -> object:
    """Return a copy with email, US phone, and IPv4 PII redacted."""
    return _redact_pii(value)


def _redact_pii(value: object) -> object:
    if isinstance(value, dict):
        return {_redact_pii_string(str(key)): _redact_pii(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_redact_pii(child) for child in value]
    if isinstance(value, str):
        return _redact_pii_string(value)
    return copy.deepcopy(value)


def _redact_secrets(value: object, identity_map: dict[str, str]) -> object:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, child in value.items():
            key_text = _redact_string(str(key), identity_map)
            compact = _compact_key(key_text)
            if _is_secret_key(key_text):
                result[key_text] = "[REDACTED]"
            elif compact in {
                "displayname",
                "connectiondisplayname",
                "connectionname",
                "connectionnamereference",
                "connectionreferencename",
                "connectionkey",
            }:
                result[key_text] = "[REDACTED]"
            elif compact in {
                "id",
                "connectionid",
                "tenantid",
                "environmentid",
                "subscriptionid",
                "apiid",
                "appid",
                "objectid",
            }:
                if isinstance(child, str):
                    result[key_text] = _redact_string(child, identity_map)
                else:
                    result[key_text] = _redact_secrets(child, identity_map)
            elif compact in {"uri", "url", "endpoint", "host"}:
                if isinstance(child, str) and URL_PATTERN.search(child):
                    result[key_text] = "[REDACTED_URL]"
                else:
                    result[key_text] = _redact_secrets(child, identity_map)
            else:
                result[key_text] = _redact_secrets(child, identity_map)
        return result
    if isinstance(value, list):
        return [_redact_secrets(child, identity_map) for child in value]
    if isinstance(value, str):
        return _redact_string(value, identity_map)
    return copy.deepcopy(value)


def contains_sensitive_value(value: object) -> bool:
    """Best-effort check for sensitive keys or access-shaped strings."""

    if isinstance(value, dict):
        for key, child in value.items():
            compact = _compact_key(key)
            if _is_secret_key(key) or compact in {"displayname"}:
                return True
            if contains_sensitive_value(child):
                return True
    elif isinstance(value, list):
        return any(contains_sensitive_value(child) for child in value)
    return False


def _unwrap_flow(envelope: object) -> dict[str, object] | None:
    if not isinstance(envelope, dict):
        return None
    if "triggers" in envelope or "actions" in envelope:
        return envelope

    for key in ("properties", "definition", "workflow", "flow", "data"):
        nested = envelope.get(key)
        if isinstance(nested, dict):
            if "triggers" in nested or "actions" in nested:
                return nested
            unwrapped = _unwrap_flow(nested)
            if unwrapped is not None:
                return unwrapped
    return None


def _flow_name(envelope: dict[str, object], fallback: str) -> str:
    properties = envelope.get("properties")
    if isinstance(properties, dict):
        for key in ("displayName", "name", "workflowName"):
            value = properties.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    for key in ("name", "displayName", "workflowName"):
        value = envelope.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    definition = _unwrap_flow(envelope)
    if definition is not None:
        for key in ("name", "displayName"):
            value = definition.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return fallback


def _extract_connection_keys(value: object) -> list[str]:
    found: list[str] = []

    def visit(item: object) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                key_text = str(key)
                compact = _compact_key(key_text)
                if CONNECTION_KEY_PATTERN.search(key_text):
                    if isinstance(child, str) and child.strip():
                        found.append("[REDACTED_CONNECTION_KEY]")
                    elif isinstance(child, dict):
                        for nested_key in (
                            "name",
                            "connectionName",
                            "id",
                            "connectionId",
                        ):
                            nested = child.get(nested_key)
                            if isinstance(nested, str) and nested.strip():
                                found.append("[REDACTED_CONNECTION_KEY]")
                if compact == "connection" and isinstance(child, dict):
                    name = child.get("name")
                    if isinstance(name, str) and name.strip():
                        found.append(name.strip())
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return list(dict.fromkeys(found))


def _find_key_recursive(value: object, key_names: set[str]) -> list[object]:
    found: list[object] = []

    def visit(item: object) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if _compact_key(key) in key_names:
                    found.append(child)
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return found


def _run_after(value: object) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, list[str]] = {}
    for predecessor, statuses in value.items():
        if isinstance(statuses, list):
            cleaned = [
                str(status).strip()
                for status in statuses
                if isinstance(status, str) and status.strip()
            ]
        elif isinstance(statuses, str):
            cleaned = [statuses.strip()] if statuses.strip() else []
        else:
            cleaned = []
        result[str(predecessor)] = cleaned
    return result


def _operation_name(name: str, data: Mapping[str, object]) -> str:
    metadata = data.get("metadata")
    if isinstance(metadata, dict):
        operation_id = metadata.get("operationMetadataId")
        if isinstance(operation_id, str) and operation_id.strip():
            return operation_id.strip()
    operation_name = data.get("operationName")
    if isinstance(operation_name, str) and operation_name.strip():
        return operation_name.strip()
    return name


def _parse_action_map(
    actions: object,
) -> list[dict[str, object]]:
    if not isinstance(actions, dict):
        return []
    parsed: list[dict[str, object]] = []
    for name, value in actions.items():
        if isinstance(value, dict):
            parsed.append(_parse_action(str(name), value))
    return parsed


def _parse_action(name: str, data: Mapping[str, object]) -> dict[str, object]:
    raw_type = data.get("type")
    if isinstance(raw_type, str) and raw_type.strip():
        action_type = raw_type.strip()
    else:
        kind = data.get("kind")
        action_type = kind.strip() if isinstance(kind, str) else "Action"
    compact_type = action_type.lower()
    run_after = _run_after(data.get("runAfter"))
    operation_name = _operation_name(name, data)
    connection_keys = _extract_connection_keys(data)

    result: dict[str, object] = {
        "name": name,
        "type": action_type,
        "operation_name": operation_name,
        "run_after": run_after,
        "runAfter": run_after,
        "connection_keys": connection_keys,
    }

    nested: dict[str, object] = {}
    children: list[dict[str, object]] = []

    if compact_type == "if":
        true_actions = _parse_action_map(data.get("actions"))
        else_value = data.get("else")
        if isinstance(else_value, dict) and "actions" in else_value:
            false_actions = _parse_action_map(else_value.get("actions"))
        else:
            false_actions = _parse_action_map(else_value)
        nested = {"true": true_actions, "false": false_actions}
        children = true_actions + false_actions
    elif compact_type == "switch":
        case_items: list[dict[str, object]] = []
        cases = data.get("cases")
        if isinstance(cases, dict):
            for case_name, case_value in cases.items():
                case_actions: list[dict[str, object]] = []
                if isinstance(case_value, dict):
                    case_actions = _parse_action_map(case_value.get("actions"))
                item: dict[str, object] = {
                    "case": str(case_name),
                    "actions": case_actions,
                }
                case_items.append(item)
                children.extend(case_actions)
        default_value = data.get("default")
        if isinstance(default_value, dict) and "actions" in default_value:
            default_actions = _parse_action_map(default_value.get("actions"))
        else:
            default_actions = _parse_action_map(default_value)
        if not default_actions:
            default_actions = _parse_action_map(data.get("else"))
        nested = {"cases": case_items, "default": default_actions}
        children.extend(default_actions)
    elif compact_type in {"foreach", "until", "scope"}:
        scoped_actions = _parse_action_map(data.get("actions"))
        nested = {"actions": scoped_actions}
        children = scoped_actions
    elif isinstance(data.get("actions"), dict):
        # Generic WDL containers (for example Do Until variants) expose
        # nested actions under the same `actions` member.
        scoped_actions = _parse_action_map(data.get("actions"))
        nested = {"actions": scoped_actions}
        children = scoped_actions

    if nested:
        result["nested"] = nested
    if children:
        result["children"] = children
    return result


def _parse_triggers(definition: Mapping[str, object]) -> list[dict[str, object]]:
    triggers = definition.get("triggers")
    if not isinstance(triggers, dict):
        return []
    parsed: list[dict[str, object]] = []
    for name, value in triggers.items():
        if not isinstance(value, dict):
            parsed.append(
                {
                    "name": str(name),
                    "type": "Unknown",
                    "operation_name": str(name),
                    "connection_keys": [],
                }
            )
            continue
        raw_type = value.get("type")
        kind = value.get("kind")
        trigger_type = (
            raw_type.strip()
            if isinstance(raw_type, str) and raw_type.strip()
            else kind.strip() if isinstance(kind, str) and kind.strip() else "Trigger"
        )
        parsed.append(
            {
                "name": str(name),
                "type": trigger_type,
                "operation_name": _operation_name(str(name), value),
                "connection_keys": _extract_connection_keys(value),
            }
        )
    return parsed


def _parse_connection_references(
    envelope: Mapping[str, object],
    definition: Mapping[str, object],
) -> list[dict[str, object]]:
    references: dict[str, object] = {}

    for source in (
        definition.get("connectionReferences"),
        _find_key_recursive(definition, {"connectionreferences"}),
    ):
        if isinstance(source, dict):
            references.update(source)
        elif isinstance(source, list):
            for item in source:
                if isinstance(item, dict):
                    references.update(item)

    properties = envelope.get("properties")
    if isinstance(properties, dict):
        source = properties.get("connectionReferences")
        if isinstance(source, dict):
            references.update(source)

    result: list[dict[str, object]] = []
    for key, value in references.items():
        if not isinstance(value, dict):
            result.append(
                {
                    "name": str(key),
                    "connectionName": None,
                    "displayName": "[REDACTED]",
                    "apiId": None,
                }
            )
            continue
        result.append(
            {
                "name": str(key),
                "connectionName": value.get("connectionName"),
                "displayName": ("[REDACTED]" if value.get("displayName") else "[REDACTED]"),
                "apiId": value.get("apiId") or value.get("id"),
            }
        )
    return result


def _redacted_scalar(value: object) -> object:
    redacted = redact_secrets({"value": value})
    if isinstance(redacted, dict):
        return redacted.get("value")
    return value


def _collect_environment_variables(
    envelope: Mapping[str, object],
    definition: Mapping[str, object],
) -> list[dict[str, object]]:
    variables: dict[str, dict[str, object]] = {}

    for found in _find_key_recursive(
        envelope,
        {"environmentvariables", "environmentvariable"},
    ):
        if not isinstance(found, dict):
            continue
        for name, value in found.items():
            if not isinstance(name, str):
                continue
            env_scalar = value
            if isinstance(value, dict):
                env_scalar = value.get("defaultValue") or value.get("value") or value.get("default")
            variables[name] = {
                "name": name,
                "value": ("[REDACTED]" if _is_secret_key(name) else _redacted_scalar(env_scalar)),
                "source": "environmentVariables",
            }

    parameters = definition.get("parameters")
    if not isinstance(parameters, dict):
        properties = envelope.get("properties")
        if isinstance(properties, dict):
            parameters = properties.get("parameters")
    if isinstance(parameters, dict):
        for name, value in parameters.items():
            if not isinstance(name, str):
                continue
            if name in variables:
                continue
            parameter_scalar: object = value
            value_type: object = None
            if isinstance(value, dict):
                value_type = value.get("type")
                parameter_scalar = value.get("defaultValue")
                if parameter_scalar is None:
                    parameter_scalar = value.get("value")
            variables[name] = {
                "name": name,
                "value": (
                    "[REDACTED]" if _is_secret_key(name) else _redacted_scalar(parameter_scalar)
                ),
                "type": value_type,
                "source": "parameters",
            }

    return list(variables.values())


def _collect_connections(
    envelope: Mapping[str, object],
    definition: Mapping[str, object],
    triggers: Iterable[dict[str, object]],
    actions: Iterable[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    references = _parse_connection_references(envelope, definition)
    connection_list: list[dict[str, object]] = []

    for reference in references:
        connection_list.append(
            {
                "name": reference["name"],
                "kind": "connectionReference",
                "connectionName": reference.get("connectionName"),
                "displayName": "[REDACTED]",
                "apiId": reference.get("apiId"),
            }
        )

    def add_keys(keys: Iterable[str], source_action: str | None) -> None:
        for key in keys:
            if not key:
                continue
            connection_list.append(
                {
                    "name": "[REDACTED_CONNECTION_KEY]",
                    "kind": "actionReference" if source_action else "triggerReference",
                    "source": source_action,
                    "displayName": "[REDACTED]",
                }
            )

    for trigger in triggers:
        keys = trigger.get("connection_keys")
        if isinstance(keys, list):
            add_keys((str(key) for key in keys), None)

    def visit_actions(items: Iterable[dict[str, object]]) -> None:
        for action in items:
            keys = action.get("connection_keys")
            if isinstance(keys, list):
                add_keys(
                    (str(key) for key in keys),
                    str(action.get("name", "")),
                )
            nested = action.get("nested")
            if isinstance(nested, dict):
                for child_key, child_group in nested.items():
                    if isinstance(child_group, list):
                        if child_key == "cases":
                            for case in child_group:
                                if isinstance(case, dict):
                                    visit_actions(case.get("actions", []))
                        else:
                            visit_actions(child_group)
                    elif isinstance(child_group, dict):
                        visit_actions([child_group])

    visit_actions(actions)

    unique: dict[str, dict[str, object]] = {}
    for connection in connection_list:
        name = str(connection.get("name", "")).strip()
        if not name:
            continue
        key = name
        if key not in unique:
            unique[key] = connection
        else:
            existing = unique[key]
            if connection.get("source") and not existing.get("source"):
                existing["source"] = connection["source"]
    return list(unique.values()), references


def parse_flow_definition(
    envelope: object,
    *,
    fallback_name: str = "Flow",
) -> dict[str, Any] | None:
    """Parse a supported WDL envelope or bare WDL mapping."""

    if not isinstance(envelope, dict):
        return None
    definition = _unwrap_flow(envelope)
    if definition is None:
        return None

    flow_name = _flow_name(envelope, fallback_name)
    triggers = _parse_triggers(definition)
    actions = _parse_action_map(definition.get("actions"))
    connections, references = _collect_connections(
        envelope,
        definition,
        triggers,
        actions,
    )
    environment_variables = _collect_environment_variables(envelope, definition)
    warnings: list[str] = []
    if not triggers:
        warnings.append("No trigger block was found in the WDL definition.")
    if not actions:
        warnings.append("No top-level action block was found in the WDL definition.")

    sensitive = contains_sensitive_value(envelope)
    if sensitive:
        warnings.append("Secret-like values and connection display names were redacted.")

    flow: dict[str, object] = {
        "flow_name": flow_name,
        "name": flow_name,
        "triggers": triggers,
        "actions": actions,
        "connections": connections,
        "connection_references": references,
        "environment_variables": environment_variables,
        "environmentVariables": environment_variables,
        "warnings": warnings,
    }
    return flow


def _safe_id(prefix: str, name: str, index: int) -> str:
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    slug = re.sub(r"[^A-Za-z0-9_]", "_", name).strip("_")
    if not slug:
        slug = "item"
    return f"{prefix}_{slug}_{digest}_{index}"


def _label(value: object, limit: int = 80) -> str:
    text = _redact_string(str(value)).replace("\n", " ").replace('"', "'")
    text = re.sub(r"[{}\[\]|<>]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "..."
    return text or "Unnamed"


def _status_label(statuses: object) -> str:
    if not isinstance(statuses, list):
        return "runAfter"
    cleaned = [
        str(status).strip() for status in statuses if isinstance(status, str) and status.strip()
    ]
    return ", ".join(cleaned) if cleaned else "runAfter"


def generate_mermaid(flow_or_report: Mapping[str, Any]) -> str:
    """Generate a Mermaid flowchart TD string for a flow or report mapping."""
    redacted = redact_secrets(dict(flow_or_report))
    redacted = redact_pii(redacted)
    if not isinstance(redacted, dict):
        raise ValueError("Redacted Mermaid input unexpectedly lost its object shape")
    flow_or_report = redacted

    flows: list[dict[str, object]]
    if isinstance(flow_or_report.get("flows"), list):
        flows = [item for item in flow_or_report["flows"] if isinstance(item, dict)]
    elif isinstance(flow_or_report.get("actions"), list):
        flows = [dict(flow_or_report)]
    else:
        flows = []

    if not flows:
        return 'flowchart TD\n  start["No flow definition found"]'

    lines = ["flowchart TD"]
    global_counter = 0
    for flow_index, flow in enumerate(flows, start=1):
        if len(flows) > 1:
            flow_name = str(flow.get("flow_name", f"Flow {flow_index}"))
            lines.append(f'  subgraph flow_{flow_index}["Flow: {_label(flow_name)}"]')
        node_ids: dict[str, str] = {}
        pending_edges: list[tuple[str, str, str]] = []
        start_id = f"start_{flow_index}"
        triggers = flow.get("triggers")
        trigger_items = triggers if isinstance(triggers, list) else []
        if trigger_items:
            trigger = trigger_items[0]
            trigger_name = (
                str(trigger.get("name", "Trigger")) if isinstance(trigger, dict) else "Trigger"
            )
            trigger_type = (
                str(trigger.get("type", "Trigger")) if isinstance(trigger, dict) else "Trigger"
            )
            lines.append(
                f'  {start_id}["Trigger: {_label(trigger_name)} ' f'({_label(trigger_type)})"]'
            )
        else:
            lines.append(f'  {start_id}["Start: no trigger detected"]')

        def apply_run_after(action: dict[str, object], action_id: str) -> None:
            run_after = action.get("run_after")
            if not isinstance(run_after, dict):
                run_after = action.get("runAfter")
            if not isinstance(run_after, dict) or not run_after:
                return
            for predecessor, statuses in run_after.items():
                pending_edges.append(
                    (
                        str(predecessor),
                        action_id,
                        _status_label(statuses),
                    )
                )

        def render_action(
            action: dict[str, object],
            parent_id: str,
        ) -> str:
            nonlocal global_counter
            global_counter += 1
            name = str(action.get("name", "Action"))
            action_type = str(action.get("type", "Action"))
            compact_type = action_type.lower()
            node_ids[name] = ""

            if compact_type in CONTAINER_TYPES or bool(action.get("nested")):
                container_id = _safe_id(
                    compact_type,
                    name,
                    global_counter,
                )
                entry_id = f"{container_id}_entry"
                node_ids[name] = entry_id
                lines.append(
                    f'  subgraph {container_id}["' f'{_label(action_type)}: {_label(name)}"]'
                )
                lines.append(f'    {entry_id}["{_label(action_type)}: {_label(name)}"]')

                nested = action.get("nested")
                nested = nested if isinstance(nested, dict) else {}

                if compact_type == "if":
                    render_branch(
                        container_id,
                        "True",
                        nested.get("true"),
                        entry_id,
                        "true",
                    )
                    render_branch(
                        container_id,
                        "False",
                        nested.get("false"),
                        entry_id,
                        "false",
                    )
                elif compact_type == "switch":
                    cases = nested.get("cases")
                    if isinstance(cases, list):
                        for case_index, case in enumerate(cases, start=1):
                            if not isinstance(case, dict):
                                continue
                            render_branch(
                                container_id,
                                f"Case {_label(case.get('case', case_index))}",
                                case.get("actions"),
                                entry_id,
                                f"case_{case_index}",
                            )
                    render_branch(
                        container_id,
                        "Default",
                        nested.get("default"),
                        entry_id,
                        "default",
                    )
                else:
                    render_branch(
                        container_id,
                        f"{action_type} actions",
                        nested.get("actions"),
                        entry_id,
                        "actions",
                    )

                lines.append("  end")
                apply_run_after(action, entry_id)
                if not action.get("run_after") and not action.get("runAfter"):
                    lines.append(f"  {parent_id} --> {entry_id}")
                return entry_id

            action_id = _safe_id(
                "action",
                name,
                global_counter,
            )
            node_ids[name] = action_id
            lines.append(f'  {action_id}["{_label(action_type)}: {_label(name)}"]')
            apply_run_after(action, action_id)
            if not action.get("run_after") and not action.get("runAfter"):
                lines.append(f"  {parent_id} --> {action_id}")
            return action_id

        def render_branch(
            container_id: str,
            branch_label: str,
            child_value: object,
            parent_id: str,
            branch_name: str,
        ) -> None:
            branch_subgraph = f"{container_id}_{branch_name}"
            branch_start = f"{branch_subgraph}_start"
            lines.append(f'    subgraph {branch_subgraph}["{_label(branch_label)}"]')
            lines.append(f'      {branch_start}(["{_label(branch_label)} branch"])')
            lines.append("    end")
            lines.append(f"    {parent_id} --> {branch_start}")

            child_actions = child_value if isinstance(child_value, list) else []
            render_action_map(child_actions, branch_start)

        def render_action_map(
            items: Iterable[dict[str, object]],
            parent_id: str,
        ) -> None:
            current_parent = parent_id
            for action in items:
                current_parent = render_action(action, current_parent)

        actions = flow.get("actions")
        action_items = actions if isinstance(actions, list) else []
        render_action_map(action_items, start_id)

        for predecessor_name, action_id, statuses in pending_edges:
            predecessor_id = node_ids.get(predecessor_name)
            if predecessor_id:
                lines.append(f"  {predecessor_id} -->|{statuses}| {action_id}")
        if len(flows) > 1:
            lines.append("  end")

    return "\n".join(lines) + "\n"


def _flatten_actions(actions: object) -> list[dict[str, object]]:
    flattened: list[dict[str, object]] = []
    if not isinstance(actions, list):
        return flattened
    for action in actions:
        if not isinstance(action, dict):
            continue
        flattened.append(action)
        nested = action.get("nested")
        if isinstance(nested, dict):
            for key, value in nested.items():
                if key == "cases" and isinstance(value, list):
                    for case in value:
                        if isinstance(case, dict):
                            flattened.extend(_flatten_actions(case.get("actions")))
                elif isinstance(value, list):
                    flattened.extend(_flatten_actions(value))
    return flattened


def _markdown_report(report: Mapping[str, Any]) -> str:
    flow_name = str(report.get("flow_name", "Unnamed flow"))
    source_format = str(report.get("source_format", "unknown"))
    lines = [
        f"# {flow_name}",
        "",
        f"**Source format:** `{source_format}`",
        "",
        "## Summary",
        "",
    ]

    triggers = report.get("triggers")
    if not isinstance(triggers, list):
        triggers = []
    lines.extend(["### Triggers", "", "| Trigger | Type |", "|---|---|"])
    if triggers:
        for trigger in triggers:
            if not isinstance(trigger, dict):
                continue
            name = _label(trigger.get("name", "Unnamed"))
            trigger_type = _label(trigger.get("type", "Trigger"))
            lines.append(f"| {name} | {trigger_type} |")
    else:
        lines.append("| No trigger found | Unknown |")

    actions = report.get("actions")
    if not isinstance(actions, list):
        actions = []
    lines.extend(["", "### Actions", "", "| Action | Type | Run after |"])
    lines.append("|---|---|---|")
    for action in _flatten_actions(actions):
        name = _label(action.get("name", "Unnamed"))
        action_type = _label(action.get("type", "Action"))
        run_after = action.get("run_after")
        if not isinstance(run_after, dict):
            run_after = {}
        if run_after:
            dependencies = "; ".join(
                f"{predecessor} ({_status_label(statuses)})"
                for predecessor, statuses in run_after.items()
            )
        else:
            dependencies = "Trigger or first step"
        lines.append(f"| {name} | {action_type} | {dependencies} |")

    connections = report.get("connections")
    if not isinstance(connections, list):
        connections = []
    lines.extend(["", "### Connections", "", "| Logical name | Kind |", "|---|---|"])
    if connections:
        for connection in connections:
            if not isinstance(connection, dict):
                continue
            name = _label(connection.get("name", "Unnamed"))
            kind = _label(connection.get("kind", "reference"))
            lines.append(f"| {name} | {kind} |")
    else:
        lines.append("| No connection references found | - |")

    environment_variables = report.get("environment_variables")
    if not isinstance(environment_variables, list):
        environment_variables = []
    lines.extend(
        [
            "",
            "### Environment variables",
            "",
            "| Name | Value | Source |",
            "|---|---|---|",
        ]
    )
    if environment_variables:
        for variable in environment_variables:
            if not isinstance(variable, dict):
                continue
            name = _label(variable.get("name", "Unnamed"))
            raw_value = variable.get("value", "[NOT PROVIDED]")
            value = (
                str(raw_value)
                if str(raw_value) in {"[REDACTED]", "[REDACTED_URL]", "[REDACTED_ID]"}
                else _label(raw_value)
            )
            source = _label(variable.get("source", "unknown"))
            lines.append(f"| {name} | {value} | {source} |")
    else:
        lines.append("| No environment variables found | - | -")

    warnings = report.get("warnings")
    if not isinstance(warnings, list):
        warnings = []
    lines.extend(["", "## Warnings", ""])
    if warnings:
        lines.extend(f"- {warning}" for warning in warnings)
    else:
        lines.append("- No analyzer warnings.")

    mermaid = str(report.get("mermaid", "flowchart TD\n"))
    lines.extend(["", "## Mermaid", "", "```mermaid", mermaid.rstrip(), "```", ""])
    return "\n".join(lines)


def _build_report(
    source_format: str,
    flows: list[dict[str, object]],
) -> dict[str, Any]:
    if not flows:
        flows = [
            {
                "flow_name": "Unnamed flow",
                "triggers": [],
                "actions": [],
                "connections": [],
                "connection_references": [],
                "environment_variables": [],
                "warnings": ["No supported WDL flow definition was found."],
            }
        ]

    first = flows[0]
    triggers: list[dict[str, object]] = []
    actions: list[dict[str, object]] = []
    connections: list[dict[str, object]] = []
    references: list[dict[str, object]] = []
    environment_variables: list[dict[str, object]] = []
    warnings: list[str] = []
    for flow in flows:
        for key, target in (
            ("triggers", triggers),
            ("actions", actions),
            ("connections", connections),
            ("connection_references", references),
            ("environment_variables", environment_variables),
            ("warnings", warnings),
        ):
            value = flow.get(key)
            if isinstance(value, list):
                for item in value:
                    if item not in target:
                        target.append(item)

    report_input: dict[str, object] = {
        "flow_name": (
            str(first.get("flow_name", "Multiple flows")) if len(flows) == 1 else "Multiple flows"
        ),
        "source_format": source_format,
        "zip_type": source_format,
        "archive_type": source_format,
        "flow_count": len(flows),
        "flows": flows,
        "triggers": triggers,
        "actions": actions,
        "connections": connections,
        "connection_references": references,
        "environment_variables": environment_variables,
        "environmentVariables": environment_variables,
        "warnings": warnings,
    }
    report = redact_secrets(report_input)
    report = redact_pii(report)
    if not isinstance(report, dict):
        raise ValueError("Redacted report unexpectedly lost its JSON object shape")
    report["mermaid"] = generate_mermaid(report)
    report = redact_secrets(report)
    report = redact_pii(report)
    if not isinstance(report, dict):
        raise ValueError("Final redacted report unexpectedly lost its JSON object shape")
    return report


def _load_json_bytes(data: bytes, fallback: str) -> dict[str, object]:
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {fallback}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {fallback}")
    return value


def analyze_package(input_path: str | Path) -> dict[str, Any]:
    """Analyze a ZIP or bare JSON file and return a redacted report."""

    source = Path(input_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Input not found: {source}")

    if source.is_dir():
        directory_flows: list[dict[str, object]] = []
        warnings: list[str] = []
        for json_path in sorted(source.rglob("*.json")):
            try:
                envelope = _load_json_bytes(
                    json_path.read_bytes(),
                    json_path.relative_to(source).as_posix(),
                )
            except ValueError as exc:
                warnings.append(str(exc))
                continue
            flow = parse_flow_definition(
                envelope,
                fallback_name=json_path.stem,
            )
            if flow is not None:
                directory_flows.append(flow)
        report = _build_report("loose_definition", directory_flows)
        if warnings:
            existing = report.get("warnings")
            if isinstance(existing, list):
                report["warnings"] = warnings + existing
        return report

    if zipfile.is_zipfile(source):
        entries = read_safe_zip(source)
        zip_type = detect_zip_type(entries)
        zip_flows: list[dict[str, object]] = []

        if zip_type == "solution_export":
            for name, data in sorted(entries.items()):
                if re.search(r"(?:^|/)workflows/[^/]+\.json$", name.lower()):
                    envelope = _load_json_bytes(data, name)
                    flow = parse_flow_definition(
                        envelope,
                        fallback_name=PurePosixPath(name).stem,
                    )
                    if flow is not None:
                        zip_flows.append(flow)
        elif zip_type == "legacy_package":
            for name, data in sorted(entries.items()):
                if re.search(
                    r"(?:^|/)microsoft\.flow/flows/[^/]+/definition\.json$",
                    name.lower(),
                ):
                    envelope = _load_json_bytes(data, name)
                    parts = PurePosixPath(name).parts
                    fallback = parts[-2] if len(parts) >= 2 else PurePosixPath(name).stem
                    flow = parse_flow_definition(
                        envelope,
                        fallback_name=fallback,
                    )
                    if flow is not None:
                        zip_flows.append(flow)
        else:
            for name, data in sorted(entries.items()):
                if not name.lower().endswith(".json"):
                    continue
                try:
                    envelope = _load_json_bytes(data, name)
                except ValueError:
                    continue
                flow = parse_flow_definition(
                    envelope,
                    fallback_name=PurePosixPath(name).stem,
                )
                if flow is not None:
                    zip_flows.append(flow)

        if not zip_flows:
            raise ValueError(f"No supported WDL flow definition found in {source.name}")
        return _build_report(zip_type, zip_flows)

    if source.suffix.lower() == ".json":
        envelope = _load_json_bytes(source.read_bytes(), source.name)
        definition = _unwrap_flow(envelope)
        if definition is None:
            raise ValueError(f"No supported WDL flow definition found in {source.name}")
        flow = parse_flow_definition(
            envelope,
            fallback_name=source.stem,
        )
        if flow is None:
            raise ValueError(f"No supported WDL flow definition found in {source.name}")
        source_format = (
            "bare_definition"
            if "triggers" in envelope or "actions" in envelope
            else "loose_definition"
        )
        return _build_report(source_format, [flow])

    raise ValueError("Input must be a ZIP archive, a bare JSON file, or a directory")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="Flow ZIP, solution ZIP, directory, or bare flow JSON",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        default="build/analyzed",
        help="Output directory for reports",
    )
    parser.add_argument(
        "--format",
        "-f",
        choices=("json", "markdown", "mermaid", "all"),
        default="all",
        help="Report format",
    )
    args = parser.parse_args()

    try:
        report = analyze_package(args.input)
        output_dir = Path(args.output_dir).expanduser()
        if not output_dir.is_absolute():
            output_dir = Path.cwd() / output_dir
        output_dir = output_dir.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)

        outputs: dict[str, str] = {}
        if args.format in {"json", "all"}:
            json_path = output_dir / "report.json"
            json_path.write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            outputs["json"] = str(json_path)
        if args.format in {"markdown", "all"}:
            markdown_path = output_dir / "report.md"
            markdown_path.write_text(
                _markdown_report(report),
                encoding="utf-8",
            )
            outputs["markdown"] = str(markdown_path)
        if args.format in {"mermaid", "all"}:
            mermaid_path = output_dir / "flow.mmd"
            mermaid_path.write_text(
                str(report.get("mermaid", "flowchart TD\n")),
                encoding="utf-8",
            )
            outputs["mermaid"] = str(mermaid_path)
    except (
        UnsafeArchiveError,
        FileNotFoundError,
        OSError,
        ValueError,
        zipfile.BadZipFile,
    ) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        return 1

    print(
        json.dumps(
            {
                "ok": True,
                "input": str(Path(args.input).resolve()),
                "output_dir": str(output_dir),
                "outputs": outputs,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
