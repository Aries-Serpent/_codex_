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

MAX_FILES = 500
MAX_INDIVIDUAL_SIZE = 32 * 1024 * 1024
MAX_TOTAL_SIZE = 128 * 1024 * 1024
URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
GUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-" r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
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
    entries: dict[str, bytes] = {}
    names: set[str] = set()
    total = 0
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
                raise UnsafeArchiveError(f"ZIP entry exceeds 32 MB: {normalized}")
            total += info.file_size
            if total > MAX_TOTAL_SIZE:
                raise UnsafeArchiveError("ZIP exceeds the 128 MB decompressed-size limit")
            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise UnsafeArchiveError(
                    f"Cannot safely read ZIP entry {normalized}: {exc}"
                ) from exc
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
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, child in value.items():
            compact = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if compact in {
                "displayname",
                "connectiondisplayname",
                "connectionname",
                "connectionnamereference",
                "connectionreferencename",
                "connectionkey",
                "password",
                "secret",
                "token",
                "apikey",
            }:
                result[str(key)] = "[REDACTED]"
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
                result[str(key)] = "[REDACTED_ID]"
            else:
                result[str(key)] = redact(child)
        return result
    if isinstance(value, list):
        return [redact(child) for child in value]
    if isinstance(value, str):
        value = URL_PATTERN.sub("[REDACTED_URL]", value)
        value = GUID_PATTERN.sub("[REDACTED_ID]", value)
        return value
    return value


def parse_actions(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []
    actions: list[dict[str, Any]] = []
    for name, item in value.items():
        if not isinstance(item, dict):
            continue
        actions.append(
            {
                "name": str(name),
                "type": str(item.get("type", "Action")),
                "runAfter": redact(item.get("runAfter", {})),
            }
        )
    return actions


def parse_triggers(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []
    return [
        {
            "name": str(name),
            "type": str(item.get("type", "Trigger")) if isinstance(item, dict) else "Trigger",
        }
        for name, item in value.items()
    ]


def render_mermaid(
    flow_name: str,
    triggers: list[dict[str, Any]],
    actions: list[dict[str, Any]],
) -> str:
    del flow_name
    lines = ["flowchart TD", '  start["Start"]']
    predecessor = "start"
    for trigger in triggers:
        node = "trigger_" + re.sub(r"[^A-Za-z0-9]", "_", trigger["name"])
        label = re.sub(r'["\n]', "'", trigger["name"])
        lines.append(f'  {node}["Trigger: {label}"]')
        lines.append(f"  {predecessor} --> {node}")
        predecessor = node
    for index, action in enumerate(actions, start=1):
        node = f"action_{index}"
        label = re.sub(r'["\n]', "'", action["name"])
        action_type = re.sub(r'["\n]', "'", action["type"])
        lines.append(f'  {node}["{action_type}: {label}"]')
        lines.append(f"  {predecessor} --> {node}")
        predecessor = node
    lines.append(f'  {predecessor} --> done["End"]')
    return "\n".join(lines) + "\n"


def analyze(path: Path) -> dict[str, Any]:
    path = path.resolve()
    if path.suffix.lower() == ".json":
        envelope = json.loads(path.read_text(encoding="utf-8"))
        source_format = "bare_definition"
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
        _name, data = candidates[0]
        envelope = json.loads(data.decode("utf-8"))
    else:
        raise UnsafeArchiveError("Input must be a ZIP or JSON file")

    wdl = unwrap(envelope)
    if wdl is None:
        raise UnsafeArchiveError("No supported WDL definition found")
    triggers = parse_triggers(wdl.get("triggers"))
    actions = parse_actions(wdl.get("actions"))
    return {
        "source_format": source_format,
        "flow_name": path.stem,
        "triggers": triggers,
        "actions": actions,
        "mermaid": render_mermaid(path.stem, triggers, actions),
    }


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
        Path(args.output).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
