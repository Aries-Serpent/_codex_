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


def read_zip(path: Path) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    total = 0
    normalized_names: set[str] = set()
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 500:
            raise ValueError("archive exceeds 500 entries")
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
            if info.file_size > 32 * 1024 * 1024:
                raise ValueError(f"entry exceeds 32 MB: {name}")
            total += info.file_size
            if total > 128 * 1024 * 1024:
                raise ValueError("archive exceeds 128 MB")
            entries[normalized] = archive.read(info)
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
    for name, item in value.items():
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "name": str(name),
                "type": str(item.get("type", "Action")),
                "runAfter": item.get("runAfter", {}),
            }
        )
    return result


def mermaid(flow_name: str, actions: list[dict[str, Any]]) -> str:
    lines = ["flowchart TD", '  start["Start"]']
    predecessor = "start"
    for index, action in enumerate(actions, start=1):
        node = f"action_{index}"
        label = re.sub(r'["\n]', "'", str(action["name"]))
        lines.append(f'  {node}["{action["type"]}: {label}"]')
        lines.append(f"  {predecessor} --> {node}")
        predecessor = node
    return "\n".join(lines) + "\n"


def analyze(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".json":
        envelope = json.loads(path.read_text(encoding="utf-8"))
        source_format = "bare_definition"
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
        name, data = candidates[0]
        envelope = json.loads(data.decode("utf-8"))
    else:
        raise ValueError("Input must be a ZIP or JSON file")

    wdl = unwrap(envelope)
    if wdl is None:
        raise ValueError("No supported WDL definition found")
    actions = parse_actions(wdl.get("actions"))
    flow_name = path.stem
    return {
        "source_format": source_format,
        "flow_name": flow_name,
        "actions": actions,
        "mermaid": mermaid(flow_name, actions),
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
