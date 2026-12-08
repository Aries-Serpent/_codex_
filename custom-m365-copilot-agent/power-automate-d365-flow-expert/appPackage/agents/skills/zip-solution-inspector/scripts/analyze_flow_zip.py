#!/usr/bin/env python3
"""Safely summarize a Power Automate export for a standalone M365 skill."""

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


def read_zip(path: Path) -> dict[str, bytes]:
    if not path.is_file():
        raise ValueError(f"ZIP not found: {path}")
    if path.stat().st_size > MAX_ZIP_SIZE:
        raise ValueError(f"archive exceeds the {MAX_ZIP_SIZE // (1024 * 1024)} MB ZIP limit")
    entries: dict[str, bytes] = {}
    total = 0
    actual_total = 0
    normalized_names: set[str] = set()
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > MAX_FILES:
            raise ValueError(f"archive exceeds {MAX_FILES} entries")
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name.startswith("/") or "\\" in name:
                raise ValueError(f"unsafe archive path: {name}")
            posix = PurePosixPath(name)
            if posix.is_absolute() or ".." in posix.parts:
                raise ValueError(f"unsafe archive path: {name}")
            normalized = posix.as_posix()
            if normalized in normalized_names:
                raise ValueError(f"duplicate archive entry: {normalized}")
            normalized_names.add(normalized)
            if info.flag_bits & 0x1:
                raise ValueError("encrypted entries are not supported")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(f"symbolic-link entries are prohibited: {name}")
            if mode and stat.S_ISCHR(mode):
                raise ValueError(f"character-device entries are prohibited: {name}")
            if mode and stat.S_ISBLK(mode):
                raise ValueError(f"block-device entries are prohibited: {name}")
            if mode and stat.S_ISFIFO(mode):
                raise ValueError(f"FIFO entries are prohibited: {name}")
            if info.file_size > MAX_INDIVIDUAL_SIZE:
                raise ValueError(
                    f"entry exceeds " f"{MAX_INDIVIDUAL_SIZE // (1024 * 1024)} MB: {name}"
                )
            total += info.file_size
            if total > MAX_TOTAL_SIZE:
                raise ValueError("archive exceeds 128 MB")
            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise ValueError(f"cannot safely read ZIP entry {name}: {exc}") from exc
            if len(data) > MAX_INDIVIDUAL_SIZE:
                raise ValueError(
                    f"entry exceeds "
                    f"{MAX_INDIVIDUAL_SIZE // (1024 * 1024)} MB "
                    f"after decompression: {name}"
                )
            actual_total += len(data)
            if actual_total > MAX_TOTAL_SIZE:
                raise ValueError("archive exceeds 128 MB after decompression")
            entries[normalized] = data
        bad_member = archive.testzip()
        if bad_member:
            raise ValueError(f"ZIP CRC check failed: {bad_member}")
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


def parse_actions(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []
    result: list[dict[str, Any]] = []

    def visit(action_map: object, branch: str | None = None, depth: int = 0) -> None:
        if not isinstance(action_map, dict):
            return
        for name, item in action_map.items():
            if not isinstance(item, dict):
                continue
            action_type = str(item.get("type", "Action"))
            result.append(
                {
                    "name": str(name),
                    "type": action_type,
                    "runAfter": item.get("runAfter", {}),
                    "branch": branch,
                    "depth": depth,
                }
            )
            compact_type = action_type.lower()
            if compact_type == "if":
                visit(item.get("actions"), "True", depth + 1)
                else_value = item.get("else")
                if isinstance(else_value, dict):
                    visit(else_value.get("actions"), "False", depth + 1)
            elif compact_type == "switch":
                cases = item.get("cases")
                if isinstance(cases, dict):
                    for case_name, case_value in cases.items():
                        if isinstance(case_value, dict):
                            visit(case_value.get("actions"), f"Case {case_name}", depth + 1)
                default_value = item.get("default")
                if isinstance(default_value, dict):
                    visit(default_value.get("actions"), "Default", depth + 1)
            elif compact_type in {
                "foreach",
                "until",
                "scope",
                "dountil",
                "dowhile",
                "repeat",
                "applytoeach",
            }:
                visit(item.get("actions"), branch, depth + 1)
            elif isinstance(item.get("actions"), dict):
                visit(item.get("actions"), branch, depth + 1)

    visit(value)
    return result


SECRET_MARKERS = (
    "password",
    "passwd",
    "secret",
    "apikey",
    "privatekey",
    "accesstoken",
    "refreshtoken",
    "bearertoken",
)


def is_secret_name(name: str) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", name.lower())
    return compact in {
        "secret",
        "clientsecret",
        "secretkey",
        "connectionkey",
        "password",
        "apikey",
    } or any(marker in compact for marker in SECRET_MARKERS)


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
        {"name": str(name), "kind": "connectionReference", "displayName": "[REDACTED]"}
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
                    "value": "[REDACTED]" if is_secret_name(str(name)) else scalar,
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
                    "value": "[REDACTED]" if is_secret_name(str(name)) else scalar,
                    "source": "environmentVariables",
                }
    return [variables[name] for name in sorted(variables)]


def mermaid(flow_name: str, actions: list[dict[str, Any]]) -> str:
    del flow_name
    lines = ["flowchart TD", '  start["Start"]']
    predecessor = "start"
    node_ids: dict[str, str] = {}
    pending_edges: list[tuple[str, str, str]] = []
    for index, action in enumerate(actions, start=1):
        node = f"action_{index}"
        node_ids[str(action["name"])] = node
        label = re.sub(r'["\n]', "'", str(action["name"]))
        branch = action.get("branch")
        branch_suffix = f" [{branch}]" if branch else ""
        lines.append(f'  {node}["{action["type"]}: {label}{branch_suffix}"]')
        run_after = action.get("runAfter")
        if isinstance(run_after, dict) and run_after:
            for predecessor_name, statuses in run_after.items():
                status_label = (
                    ", ".join(str(status) for status in statuses)
                    if isinstance(statuses, list)
                    else str(statuses)
                )
                pending_edges.append((str(predecessor_name), node, status_label or "runAfter"))
        else:
            lines.append(f"  {predecessor} --> {node}")
        predecessor = node
    for predecessor_name, action_id, status_label in pending_edges:
        predecessor_id = node_ids.get(predecessor_name)
        if predecessor_id:
            lines.append(f"  {predecessor_id} -->|{status_label}| {action_id}")
    return "\n".join(lines) + "\n"


def analyze(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".json":
        envelope = json.loads(path.read_text(encoding="utf-8"))
        source_format = "bare_definition"
        candidates = [(path.name, json.dumps(envelope).encode("utf-8"))]
    elif zipfile.is_zipfile(path):
        entries = read_zip(path)
        lower_names = [name.lower() for name in entries]
        if any(re.search(r"(?:^|/)workflows/[^/]+\.json$", name) for name in lower_names):
            source_format = "solution_export"
            candidates = [
                (name, data)
                for name, data in entries.items()
                if re.search(r"(?:^|/)workflows/[^/]+\.json$", name.lower())
            ]
        elif any(
            re.search(r"(?:^|/)microsoft\.flow/flows/[^/]+/definition\.json$", name)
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
            raise ValueError("No supported WDL JSON found")
    else:
        raise ValueError("Input must be a ZIP or JSON file")

    flows: list[dict[str, Any]] = []
    for candidate_name, data in candidates:
        try:
            envelope = json.loads(data.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"No valid JSON in flow candidate {candidate_name}: {exc}") from exc
        wdl = unwrap(envelope)
        if wdl is None:
            continue
        actions = parse_actions(wdl.get("actions"))
        flow_name = candidate_name.rsplit("/", 1)[-1]
        if flow_name.lower().endswith(".json"):
            flow_name = flow_name[:-5]
        flows.append(
            {
                "flow_name": flow_name,
                "triggers": wdl.get("triggers", {}),
                "actions": actions,
                "connections": collect_connections(envelope),
                "environment_variables": collect_environment_variables(envelope),
            }
        )
    if not flows:
        raise ValueError("No supported WDL definition found")

    first = flows[0]
    if len(flows) == 1:
        aggregate_mermaid = mermaid(first["flow_name"], first["actions"])
    else:
        aggregate_mermaid_lines = ["flowchart TD"]
        for index, flow in enumerate(flows, start=1):
            flow_mermaid = mermaid(str(flow["flow_name"]), flow["actions"])
            aggregate_mermaid_lines.append(f'  subgraph flow_{index}["Flow: {flow["flow_name"]}"]')
            aggregate_mermaid_lines.extend(f"    {line}" for line in flow_mermaid.splitlines()[1:])
            aggregate_mermaid_lines.append("  end")
        aggregate_mermaid = "\n".join(aggregate_mermaid_lines) + "\n"
    aggregate_actions = [
        action for flow in flows for action in flow["actions"] if isinstance(action, dict)
    ]
    connections: list[dict[str, Any]] = []
    environment_variables: list[dict[str, Any]] = []
    for flow in flows:
        for connection in flow["connections"]:
            if connection not in connections:
                connections.append(connection)
        for variable in flow["environment_variables"]:
            if variable not in environment_variables:
                environment_variables.append(variable)
    return {
        "source_format": source_format,
        "flow_name": first["flow_name"] if len(flows) == 1 else path.stem,
        "flow_count": len(flows),
        "flows": flows,
        "actions": aggregate_actions,
        "connections": connections,
        "environment_variables": environment_variables,
        "mermaid": aggregate_mermaid,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", default="-")
    args = parser.parse_args()
    try:
        report = analyze(Path(args.input))
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    text = json.dumps(report, indent=2) + "\n"
    if args.output == "-":
        print(text, end="")
    else:
        Path(args.output).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
