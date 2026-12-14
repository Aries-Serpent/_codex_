#!/usr/bin/env python3
"""Resolve app and declarative-agent manifest references."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_APP_MANIFEST = PROJECT_ROOT / "appPackage" / "manifest.json"
INSTRUCTION_MACRO = re.compile(
    r"\$\[file\(\s*['\"]([^'\"]+)['\"]\s*\)\]",
)


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"{path}: JSON root must be an object")
    return value


def safe_app_relative(path: str) -> Path:
    value = Path(path.replace("\\", "/"))
    if value.is_absolute() or ".." in value.parts:
        raise ValueError(f"Unsafe relative reference: {path}")
    return value


def iter_ref_entries(value: object) -> Iterator[dict]:
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                yield item
            elif isinstance(item, str):
                yield {"name": item, "file": item}
    elif isinstance(value, dict):
        for key in ("items", "files", "entries"):
            nested = value.get(key)
            if nested is not None:
                yield from iter_ref_entries(nested)
        if any(key in value for key in ("file", "path", "name")):
            yield value


def resolve_entry_file(
    base: Path,
    entry: dict,
    *,
    kind: str,
) -> Path | None:
    if kind == "skills":
        folder = entry.get("folder")
        if isinstance(folder, str):
            return base / safe_app_relative(folder) / "SKILL.md"
    raw = entry.get("file") or entry.get("path")
    if isinstance(raw, str):
        return base / safe_app_relative(raw)
    folder = entry.get("folder")
    if isinstance(folder, str) and kind == "skills":
        return base / safe_app_relative(folder) / "SKILL.md"
    name = entry.get("name")
    if isinstance(name, str):
        if kind == "skills":
            return base / "skills" / name / "SKILL.md"
        if kind == "knowledge":
            return base / "knowledge" / name
    return None


def resolve_app_manifest(app_manifest: Path) -> dict[str, list[dict]]:
    app_manifest = app_manifest.resolve()
    app_root = app_manifest.parent
    manifest = load_json(app_manifest)
    resolved: dict[str, list[dict]] = {
        "icons": [],
        "localization": [],
        "declarative_agents": [],
        "instructions": [],
        "actions": [],
        "skills": [],
        "knowledge": [],
    }

    icons = manifest.get("icons")
    if isinstance(icons, dict):
        for icon_name in ("color", "outline"):
            raw = icons.get(icon_name)
            if isinstance(raw, str):
                resolved["icons"].append(
                    {
                        "name": icon_name,
                        "path": str(app_root / safe_app_relative(raw)),
                        "exists": (app_root / safe_app_relative(raw)).is_file(),
                    }
                )

    localization = manifest.get("localizationInfo")
    if isinstance(localization, dict):
        languages = localization.get("additionalLanguages")
        if isinstance(languages, list):
            for language in languages:
                if not isinstance(language, dict):
                    continue
                raw = language.get("file")
                if isinstance(raw, str):
                    path = app_root / safe_app_relative(raw)
                    resolved["localization"].append(
                        {
                            "name": language.get("languageTag", "unknown"),
                            "path": str(path),
                            "exists": path.is_file(),
                        }
                    )

    copilot_agents = manifest.get("copilotAgents")
    declarative = []
    if isinstance(copilot_agents, dict):
        declarative = copilot_agents.get("declarativeAgents", [])
    if isinstance(declarative, list):
        for entry in declarative:
            if not isinstance(entry, dict):
                continue
            raw = entry.get("file")
            if not isinstance(raw, str):
                continue
            path = app_root / safe_app_relative(raw)
            item = {
                "name": entry.get("id", path.stem),
                "path": str(path),
                "exists": path.is_file(),
            }
            resolved["declarative_agents"].append(item)
            if not path.is_file():
                continue

            agent = load_json(path)
            agent_base = path.parent

            instruction = agent.get("instructions")
            if isinstance(instruction, str):
                if instruction.startswith("$[file("):
                    match = INSTRUCTION_MACRO.fullmatch(instruction.strip())
                    if match:
                        target = agent_base / safe_app_relative(match.group(1))
                        resolved["instructions"].append(
                            {
                                "name": item["name"],
                                "path": str(target),
                                "exists": target.is_file(),
                            }
                        )
                elif instruction.endswith(".txt"):
                    target = agent_base / safe_app_relative(instruction)
                    resolved["instructions"].append(
                        {
                            "name": item["name"],
                            "path": str(target),
                            "exists": target.is_file(),
                        }
                    )
                else:
                    resolved["instructions"].append(
                        {
                            "name": item["name"],
                            "inline": True,
                            "text": instruction,
                            "exists": True,
                        }
                    )

            actions = agent.get("actions")
            if actions:
                for entry_item in iter_ref_entries(actions):
                    action_target = resolve_entry_file(
                        agent_base,
                        entry_item,
                        kind="actions",
                    )
                    if action_target is not None:
                        resolved["actions"].append(
                            {
                                "name": entry_item.get("name", "action"),
                                "path": str(action_target),
                                "exists": action_target.is_file(),
                            }
                        )

            skills = agent.get("agent_skills")
            if skills:
                for entry_item in iter_ref_entries(skills):
                    skill_target = resolve_entry_file(
                        agent_base,
                        entry_item,
                        kind="skills",
                    )
                    if skill_target is not None:
                        resolved["skills"].append(
                            {
                                "name": entry_item.get("name", "skill"),
                                "path": str(skill_target),
                                "exists": skill_target.is_file(),
                            }
                        )

    return resolved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "manifest",
        nargs="?",
        type=Path,
        default=DEFAULT_APP_MANIFEST,
        help="App manifest or appPackage directory",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Return nonzero when a resolved reference is missing",
    )
    args = parser.parse_args()

    source = args.manifest.resolve()
    if source.is_dir():
        source = source / "manifest.json"
    if not source.is_file():
        print(f"ERROR: manifest not found: {source}", file=sys.stderr)
        return 1

    try:
        resolved = resolve_app_manifest(source)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(resolved, indent=2, sort_keys=True))
    else:
        for category, entries in resolved.items():
            print(category)
            for entry in entries:
                marker = "OK" if entry["exists"] else "MISSING"
                if entry.get("inline"):
                    detail = "[inline instruction]"
                else:
                    detail = str(entry.get("path") or "[no path]")
                print(f"  {marker} {entry['name']}: {detail}")

    if args.check:
        missing = []
        for entries in resolved.values():
            for entry in entries:
                if not entry["exists"]:
                    missing.append(entry)
        return 1 if missing else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
