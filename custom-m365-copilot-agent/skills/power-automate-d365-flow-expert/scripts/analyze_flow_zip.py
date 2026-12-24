#!/usr/bin/env python3
"""Safely summarize uploaded Power Automate flow exports."""

from __future__ import annotations

import argparse
import json
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

MAX_FILES = 350
MAX_INDIVIDUAL_SIZE = 25 * 1024 * 1024
MAX_TOTAL_SIZE = 128 * 1024 * 1024
MAX_ZIP_SIZE = 50 * 1024 * 1024
URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
GUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-" r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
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
BEARER_VALUE_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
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


class UnsafeArchiveError(ValueError):
    """Raised when an uploaded archive is unsafe."""


def safe_relative(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise UnsafeArchiveError(f"Unsafe ZIP entry name: {name!r}")
    if name.startswith("/") or re.match(r"^[A-Za-z]:/", name):
        raise UnsafeArchiveError(f"Absolute ZIP entry name: {name}")
    posix = PurePosixPath(name)
    if posix.is_absolute() or ".." in posix.parts:
        raise UnsafeArchiveError(f"Unsafe ZIP entry path: {name}")
    return posix


def read_safe_zip(path: Path) -> dict[str, bytes]:
    if not path.is_file():
        raise UnsafeArchiveError(f"ZIP not found: {path}")
    if path.stat().st_size > MAX_ZIP_SIZE:
        raise UnsafeArchiveError(
            f"ZIP exceeds the {MAX_ZIP_SIZE // (1024 * 1024)} MB archive limit"
        )
    entries: dict[str, bytes] = {}
    names: set[str] = set()
    total = 0
    actual_total = 0
    with zipfile.ZipFile(path, "r") as archive:
        if len(archive.infolist()) > MAX_FILES:
            raise UnsafeArchiveError(f"ZIP exceeds {MAX_FILES} entries")
        for info in archive.infolist():
            if info.is_dir():
                continue
            normalized = safe_relative(info.filename).as_posix()
            if normalized in names:
                raise UnsafeArchiveError(f"Duplicate normalized ZIP entry: {normalized}")
            names.add(normalized)
            if info.flag_bits & 0x1:
                raise UnsafeArchiveError(f"Encrypted ZIP entries are prohibited: {normalized}")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UnsafeArchiveError(f"Symbolic-link ZIP entries are prohibited: {normalized}")
            if mode and stat.S_ISCHR(mode):
                raise UnsafeArchiveError(
                    f"Character-device ZIP entries are prohibited: {normalized}"
                )
            if mode and stat.S_ISBLK(mode):
                raise UnsafeArchiveError(f"Block-device ZIP entries are prohibited: {normalized}")
            if mode and stat.S_ISFIFO(mode):
                raise UnsafeArchiveError(f"FIFO ZIP entries are prohibited: {normalized}")
            if info.file_size > MAX_INDIVIDUAL_SIZE:
                raise UnsafeArchiveError(
                    f"ZIP entry exceeds " f"{MAX_INDIVIDUAL_SIZE // (1024 * 1024)} MB: {normalized}"
                )
            total += info.file_size
            if total > MAX_TOTAL_SIZE:
                raise UnsafeArchiveError("ZIP exceeds the 128 MB decompressed-size limit")
            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise UnsafeArchiveError(
                    f"Cannot safely read ZIP entry {normalized}: {exc}"
                ) from exc
            if len(data) > MAX_INDIVIDUAL_SIZE:
                raise UnsafeArchiveError(
                    f"ZIP entry exceeds "
                    f"{MAX_INDIVIDUAL_SIZE // (1024 * 1024)} MB "
                    f"after decompression: {normalized}"
                )
            actual_total += len(data)
            if actual_total > MAX_TOTAL_SIZE:
                raise UnsafeArchiveError(
                    "ZIP exceeds the 128 MB decompressed-size limit after decompression"
                )
            entries[normalized] = data
        bad_member = archive.testzip()
        if bad_member:
            raise UnsafeArchiveError(f"ZIP CRC check failed for entry: {bad_member}")
    return entries


def unwrap(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if "triggers" in value or "actions" in value:
        return value
    for key in ("properties", "definition", "workflow", "flow", "data"):
        child = value.get(key)
        if isinstance(child, dict):
            found = unwrap(child)
            if found is not None:
                return found
    return None


def redact(value: object) -> object:
    return _redact(value, {})


def _redact_pii_string(value: str) -> str:
    """Redact email addresses, US-style phone numbers, and IPv4 addresses."""
    value = EMAIL_PATTERN.sub("[REDACTED]", value)
    value = US_PHONE_PATTERN.sub("[REDACTED]", value)
    value = IPV4_PATTERN.sub("[REDACTED]", value)
    return value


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
    return value


def _redact_string(value: str, identity_map: dict[str, str]) -> str:
    value = PRIVATE_KEY_PATTERN.sub("[REDACTED]", value)
    value = BEARER_VALUE_PATTERN.sub("[REDACTED]", value)
    value = MASKED_SECRET_PATTERN.sub("[REDACTED]", value)
    value = JWT_PATTERN.sub("[REDACTED]", value)
    value = AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", value)
    value = GITHUB_TOKEN_PATTERN.sub("[REDACTED]", value)
    value = _redact_pii_string(value)

    def replace_assignment(match: re.Match[str]) -> str:
        if is_secret_name(match.group("name").strip("\"'")):
            return "[REDACTED]"
        return match.group(0)

    value = CREDENTIAL_ASSIGNMENT_PATTERN.sub(replace_assignment, value)
    value = URL_PATTERN.sub("[REDACTED_URL]", value)
    if GUID_PATTERN.search(value):

        def replace_guid(match: re.Match[str]) -> str:
            original = match.group(0).lower()
            if original not in identity_map:
                identity_map[original] = f"[REDACTED_ID_{len(identity_map) + 1}]"
            return identity_map[original]

        value = GUID_PATTERN.sub(replace_guid, value)
    return value


def _redact(value: object, identity_map: dict[str, str]) -> object:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, child in value.items():
            compact = re.sub(r"[^a-z0-9]", "", str(key).lower())
            redacted_key = _redact_string(str(key), identity_map)
            if compact in {
                "displayname",
                "connectiondisplayname",
                "connectionname",
                "connectionnamereference",
                "connectionreferencename",
            }:
                result[redacted_key] = "[REDACTED]"
            elif is_secret_name(str(key)):
                result[redacted_key] = "[REDACTED]"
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
                    result[redacted_key] = _redact_string(child, identity_map)
                else:
                    result[redacted_key] = _redact(child, identity_map)
            else:
                result[redacted_key] = _redact(child, identity_map)
        return result
    if isinstance(value, list):
        return [_redact(child, identity_map) for child in value]
    if isinstance(value, str):
        return _redact_string(value, identity_map)
    return value


def parse_actions(
    value: object,
    identity_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []

    if identity_map is None:
        identity_map = {}
    actions: list[dict[str, Any]] = []

    def visit(
        action_map: object,
        branch: str | None = None,
        depth: int = 0,
        branch_parent: str | None = None,
        branch_predecessor: str | None = None,
    ) -> None:
        if not isinstance(action_map, dict):
            return
        previous_action_name: str | None = None
        for name, item in action_map.items():
            if not isinstance(item, dict):
                continue
            action_name = _redact_string(str(name), identity_map)
            action_type = _redact_string(str(item.get("type", "Action")), identity_map)
            action_branch_predecessor = (
                previous_action_name if previous_action_name is not None else branch_predecessor
            )
            actions.append(
                {
                    "name": action_name,
                    "type": action_type,
                    "runAfter": _redact(item.get("runAfter", {}), identity_map),
                    "branch": branch,
                    "depth": depth,
                    "branch_parent": branch_parent,
                    "branch_predecessor": action_branch_predecessor,
                }
            )
            previous_action_name = action_name

            compact_type = action_type.lower()
            if compact_type == "if":
                visit(
                    item.get("actions"),
                    "True",
                    depth + 1,
                    action_name,
                    action_name,
                )
                else_value = item.get("else")
                if isinstance(else_value, dict):
                    if "actions" in else_value:
                        visit(
                            else_value.get("actions"),
                            "False",
                            depth + 1,
                            action_name,
                            action_name,
                        )
                    else:
                        visit(
                            else_value,
                            "False",
                            depth + 1,
                            action_name,
                            action_name,
                        )
            elif compact_type == "switch":
                cases = item.get("cases")
                if isinstance(cases, dict):
                    for case_name, case_value in cases.items():
                        if isinstance(case_value, dict):
                            visit(
                                case_value.get("actions"),
                                f"Case {case_name}",
                                depth + 1,
                                action_name,
                                action_name,
                            )
                default_value = item.get("default")
                if isinstance(default_value, dict):
                    if "actions" in default_value:
                        visit(
                            default_value.get("actions"),
                            "Default",
                            depth + 1,
                            action_name,
                            action_name,
                        )
                    else:
                        visit(
                            default_value,
                            "Default",
                            depth + 1,
                            action_name,
                            action_name,
                        )
            elif compact_type in {"foreach", "until", "scope"}:
                visit(
                    item.get("actions"),
                    branch,
                    depth + 1,
                    branch_parent,
                    action_name,
                )
            elif isinstance(item.get("actions"), dict):
                visit(
                    item.get("actions"),
                    branch,
                    depth + 1,
                    branch_parent,
                    action_name,
                )

    visit(value)
    return actions


def parse_triggers(
    value: object,
    identity_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []
    if identity_map is None:
        identity_map = {}
    return [
        {
            "name": _redact_string(str(name), identity_map),
            "type": (
                _redact_string(str(item.get("type", "Trigger")), identity_map)
                if isinstance(item, dict)
                else "Trigger"
            ),
        }
        for name, item in value.items()
    ]


SECRET_MARKERS = (
    "password",
    "passwd",
    "secret",
    "apikey",
    "privatekey",
    "accesstoken",
    "refreshtoken",
    "bearertoken",
    "authorization",
    "credential",
    "authtoken",
    "clienttoken",
    "token",
    "sharedsecret",
    "secretkey",
    "connectionkey",
)


def is_secret_name(name: str) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", name.lower())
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


def redact_scalar(value: Any) -> Any:
    identity_map: dict[str, str] = {}
    if isinstance(value, str):
        return _redact_string(value, identity_map)
    if isinstance(value, dict):
        return _redact(value, identity_map)
    if isinstance(value, list):
        return [_redact(child, identity_map) for child in value]
    return value


def collect_connections(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    references: dict[str, Any] = {}
    wdl = unwrap(envelope)
    if isinstance(wdl, dict):
        found = wdl.get("connectionReferences")
        if isinstance(found, dict):
            references.update(found)
    properties = envelope.get("properties")
    if isinstance(properties, dict):
        found = properties.get("connectionReferences")
        if isinstance(found, dict):
            references.update(found)
    return [
        {
            "name": str(name),
            "kind": "connectionReference",
            "displayName": "[REDACTED]",
        }
        for name, value in sorted(references.items())
        if isinstance(value, dict)
    ]


def collect_environment_variables(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    variables: dict[str, dict[str, Any]] = {}
    wdl = unwrap(envelope)
    if isinstance(wdl, dict):
        parameters = wdl.get("parameters")
        if isinstance(parameters, dict):
            for name, value in parameters.items():
                scalar: Any = value
                if isinstance(value, dict):
                    scalar = value.get("defaultValue")
                    if scalar is None:
                        scalar = value.get("value")
                variables[str(name)] = {
                    "name": str(name),
                    "value": ("[REDACTED]" if is_secret_name(str(name)) else redact_scalar(scalar)),
                    "source": "parameters",
                }
        environment = wdl.get("environmentVariables")
        if isinstance(environment, dict):
            for name, value in environment.items():
                scalar: Any = value
                if isinstance(value, dict):
                    scalar = value.get("defaultValue") or value.get("value") or value.get("default")
                variables[str(name)] = {
                    "name": str(name),
                    "value": ("[REDACTED]" if is_secret_name(str(name)) else redact_scalar(scalar)),
                    "source": "environmentVariables",
                }
    properties = envelope.get("properties")
    if isinstance(properties, dict):
        parameters = properties.get("parameters")
        if isinstance(parameters, dict):
            for name, value in parameters.items():
                if str(name) in variables:
                    continue
                scalar: Any = value
                if isinstance(value, dict):
                    scalar = value.get("defaultValue")
                    if scalar is None:
                        scalar = value.get("value")
                variables[str(name)] = {
                    "name": str(name),
                    "value": ("[REDACTED]" if is_secret_name(str(name)) else redact_scalar(scalar)),
                    "source": "properties.parameters",
                }
    return [variables[name] for name in sorted(variables)]


def render_mermaid(
    flow_name: str,
    triggers: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    prefix: str = "",
) -> str:
    del flow_name
    identity_map: dict[str, str] = {}
    start = f"{prefix}_start" if prefix else "start"
    done = f"{prefix}_done" if prefix else "done"
    lines = ["flowchart TD", f'  {start}["Start"]']
    predecessor = start
    node_ids: dict[str, str] = {}
    pending_edges: list[tuple[str, str, str]] = []
    for trigger in triggers:
        node = (f"{prefix}_trigger_" if prefix else "trigger_") + re.sub(
            r"[^A-Za-z0-9]", "_", trigger["name"]
        )
        node_ids[str(trigger["name"])] = node
        label = re.sub(r'["\n]', "'", _redact_string(str(trigger["name"]), identity_map))
        lines.append(f'  {node}["Trigger: {label}"]')
        lines.append(f"  {predecessor} --> {node}")
        predecessor = node
    previous_action: dict[str, Any] | None = None
    for index, action in enumerate(actions, start=1):
        node = f"{prefix}_action_{index}" if prefix else f"action_{index}"
        node_ids[str(action["name"])] = node
        label = re.sub(r'["\n]', "'", _redact_string(str(action["name"]), identity_map))
        action_type = re.sub(r'["\n]', "'", _redact_string(str(action["type"]), identity_map))
        branch = action.get("branch")
        if branch is not None:
            branch = _redact_string(str(branch), identity_map)
        branch_suffix = f" [{branch}]" if branch else ""
        lines.append(f'  {node}["{action_type}: {label}{branch_suffix}"]')
        run_after = action.get("runAfter")
        if isinstance(run_after, dict) and run_after:
            for predecessor_name, statuses in run_after.items():
                status_label = (
                    ", ".join(_redact_string(str(status), identity_map) for status in statuses)
                    if isinstance(statuses, list)
                    else _redact_string(str(statuses), identity_map)
                )
                pending_edges.append((str(predecessor_name), node, status_label or "runAfter"))
        else:
            branch_parent = action.get("branch_parent")
            parent_id = node_ids.get(str(branch_parent)) if isinstance(branch_parent, str) else None
            if branch is not None and parent_id:
                branch_predecessor = action.get("branch_predecessor")
                predecessor_id = (
                    node_ids.get(str(branch_predecessor))
                    if isinstance(branch_predecessor, str)
                    else None
                )
                if predecessor_id and predecessor_id != parent_id:
                    lines.append(f"  {predecessor_id} --> {node}")
                elif predecessor_id:
                    lines.append(f"  {parent_id} -->|{branch}| {node}")
                else:
                    lines.append(f"  {parent_id} -->|{branch}| {node}")
            elif (
                previous_action is not None
                and previous_action.get("branch") is not None
                and branch is None
            ):
                previous_parent = previous_action.get("branch_parent")
                previous_parent_id = (
                    node_ids.get(str(previous_parent)) if isinstance(previous_parent, str) else None
                )
                if previous_parent_id:
                    lines.append(f"  {previous_parent_id} --> {node}")
                else:
                    lines.append(f"  {predecessor} --> {node}")
            else:
                lines.append(f"  {predecessor} --> {node}")
        predecessor = node
        previous_action = action
    for predecessor_name, action_id, status_label in pending_edges:
        predecessor_id = node_ids.get(predecessor_name)
        if predecessor_id:
            lines.append(f"  {predecessor_id} -->|{status_label}| {action_id}")
    lines.append(f'  {predecessor} --> {done}["End"]')
    return "\n".join(lines) + "\n"


def analyze(path: Path) -> dict[str, Any]:
    path = path.resolve()
    identity_map: dict[str, str] = {}
    if path.suffix.lower() == ".json":
        envelope = json.loads(path.read_text(encoding="utf-8"))
        source_format = "bare_definition"
        candidates = [(path.name, json.dumps(envelope).encode("utf-8"))]
    elif zipfile.is_zipfile(path):
        entries = read_safe_zip(path)
        lower_names = [name.lower() for name in entries]
        if any(re.search(r"(?:^|/)workflows/[^/]+\.json$", name) for name in lower_names):
            source_format = "solution_export"
            candidates = [
                (name, data)
                for name, data in entries.items()
                if re.search(r"(?:^|/)workflows/[^/]+\.json$", name.lower())
            ]
        elif any(
            re.search(
                r"(?:^|/)microsoft\.flow/flows/[^/]+/definition\.json$",
                name,
            )
            for name in lower_names
        ):
            source_format = "legacy_package"
            candidates = [
                (name, data)
                for name, data in entries.items()
                if re.search(
                    r"(?:^|/)microsoft\.flow/flows/[^/]+/definition\.json$",
                    name.lower(),
                )
            ]
        else:
            source_format = "loose_definition"
            candidates = [
                (name, data) for name, data in entries.items() if name.lower().endswith(".json")
            ]
        if not candidates:
            raise UnsafeArchiveError("No supported WDL JSON found")
    else:
        raise UnsafeArchiveError("Input must be a ZIP or JSON file")

    flows: list[dict[str, Any]] = []
    for candidate_name, data in candidates:
        try:
            envelope = json.loads(data.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise UnsafeArchiveError(
                f"No valid JSON in flow candidate {candidate_name}: {exc}"
            ) from exc
        wdl = unwrap(envelope)
        if wdl is None:
            continue
        triggers = parse_triggers(wdl.get("triggers"), identity_map)
        actions = parse_actions(wdl.get("actions"), identity_map)
        flow_name = candidate_name.rsplit("/", 1)[-1]
        if flow_name.lower().endswith(".json"):
            flow_name = flow_name[:-5]
        flow_name = _redact_string(flow_name, identity_map)
        flows.append(
            {
                "flow_name": flow_name,
                "triggers": triggers,
                "actions": actions,
                "connections": collect_connections(envelope),
                "environment_variables": collect_environment_variables(envelope),
            }
        )
    if not flows:
        raise UnsafeArchiveError("No supported WDL definition found")

    first = flows[0]
    triggers = []
    actions = []
    for flow in flows:
        triggers.extend(flow["triggers"])
        actions.extend(flow["actions"])
    if len(flows) == 1:
        mermaid = render_mermaid(first["flow_name"], triggers, actions)
    else:
        aggregate_mermaid = ["flowchart TD"]
        for index, flow in enumerate(flows, start=1):
            flow_mermaid = render_mermaid(
                str(flow["flow_name"]),
                flow["triggers"],
                flow["actions"],
                prefix=f"flow_{index}",
            )
            aggregate_mermaid.append(f'  subgraph flow_{index}["Flow: {flow["flow_name"]}"]')
            aggregate_mermaid.extend(f"    {line}" for line in flow_mermaid.splitlines()[1:])
            aggregate_mermaid.append("  end")
        mermaid = "\n".join(aggregate_mermaid) + "\n"
    connections: list[dict[str, Any]] = []
    environment_variables: list[dict[str, Any]] = []
    for flow in flows:
        for connection in flow["connections"]:
            if connection not in connections:
                connections.append(connection)
        for variable in flow["environment_variables"]:
            if variable not in environment_variables:
                environment_variables.append(variable)
    report = {
        "source_format": source_format,
        "zip_type": source_format,
        "archive_type": source_format,
        "flow_name": first["flow_name"] if len(flows) == 1 else "Multiple flows",
        "flow_count": len(flows),
        "flows": flows,
        "triggers": triggers,
        "actions": actions,
        "connections": connections,
        "connection_references": [],
        "environment_variables": environment_variables,
        "environmentVariables": environment_variables,
        "warnings": [],
        "mermaid": mermaid,
    }
    report = _redact(report, identity_map)
    return redact_pii(report)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", default="-")
    args = parser.parse_args()
    try:
        report = analyze(args.input)
    except (
        OSError,
        ValueError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
    ) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        return 1
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output == "-":
        print(text, end="")
    else:
        output_path = Path(args.output)
        output_path.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
