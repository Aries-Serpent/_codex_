#!/usr/bin/env python3
"""Resolve app and declarative-agent manifest references relative to their files."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_APP_MANIFEST = PROJECT_ROOT / "appPackage" / "manifest.json"
INSTRUCTION_MACRO = re.compile(
    r"\$\[file\(\s*['\"]([^'\"]+)['\"]\s*\)\]",
)


def load_json(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: JSON root must be an object")
    return value


def safe_app_relative(path: str) -> PurePosixPath:
    value = path.replace("\\", "/")
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"Unsafe relative reference: {path}")
    return pure


def iter_ref_entries(value: object) -> Iterable[dict[str, object]]:
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                yield item
            elif isinstance(item, str):
                yield {"name": item, "file": item}
    elif isinstance(value, dict):
        for key in ("items", "files", "entries"):
            nested = value.get(key)
            if isinstance(nested, (dict, list)):
                yield from iter_ref_entries(nested)
        if any(key in value for key in ("file", "path", "name")):
            yield value


def resolve_entry_file(
    base: Path,
    entry: dict[str, object],
    *,
    kind: str,
) -> Path | None:
    if kind == "skills":
        folder = entry.get("folder")
        if isinstance(folder, str):
            target = base / safe_app_relative(folder) / "SKILL.md"
            return target
    raw = entry.get("file") or entry.get("path") or entry.get("folder")
    if isinstance(raw, str):
        return base / safe_app_relative(raw)
    name = entry.get("name")
    if isinstance(name, str):
        if kind == "skills":
            return base / "skills" / name / "SKILL.md"
        if kind == "knowledge":
            return base / "knowledge" / name
    return None


def resolve_app_manifest(
    app_manifest: str | Path,
) -> dict[str, list[dict[str, object]]]:
    manifest_path = Path(app_manifest).expanduser().resolve()
    app_root = manifest_path.parent
    manifest = load_json(manifest_path)
    resolved: dict[str, list[dict[str, object]]] = {
        "icons": [],
        "localization": [],
        "declarative_agents": [],
        "instructions": [],
        "actions": [],
        "skills": [],
        "knowledge": [],
        "adaptive_cards": [],
        "plugins": [],
    }

    icons = manifest.get("icons")
    if isinstance(icons, dict):
        for icon_name in ("color", "outline"):
            raw = icons.get(icon_name)
            if isinstance(raw, str):
                target = app_root / safe_app_relative(raw)
                resolved["icons"].append(
                    {
                        "name": icon_name,
                        "path": str(target),
                        "exists": target.is_file(),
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
                    target = app_root / safe_app_relative(raw)
                    resolved["localization"].append(
                        {
                            "name": language.get("languageTag", "unknown"),
                            "path": str(target),
                            "exists": target.is_file(),
                        }
                    )

    copilot_agents = manifest.get("copilotAgents")
    declarative = (
        copilot_agents.get("declarativeAgents")
        if isinstance(copilot_agents, dict)
        else []
    )
    if isinstance(declarative, list):
        for entry in declarative:
            if not isinstance(entry, dict):
                continue
            raw = entry.get("file")
            if not isinstance(raw, str):
                continue
            target = app_root / safe_app_relative(raw)
            name = str(entry.get("id", target.stem))
            resolved["declarative_agents"].append(
                {
                    "name": name,
                    "path": str(target),
                    "exists": target.is_file(),
                }
            )
            if not target.is_file():
                continue

            agent = load_json(target)
            agent_base = target.parent

            instruction = agent.get("instructions")
            if isinstance(instruction, str):
                instruction_match = INSTRUCTION_MACRO.fullmatch(instruction.strip())
                if instruction_match:
                    instruction_name = instruction_match.group(1)
                    instruction_target = agent_base / safe_app_relative(instruction_name)
                    resolved["instructions"].append(
                        {
                            "name": name,
                            "path": str(instruction_target),
                            "exists": instruction_target.is_file(),
                        }
                    )
                else:
                    resolved["instructions"].append(
                        {
                            "name": name,
                            "path": str(target),
                            "exists": True,
                        }
                    )

            actions = agent.get("actions")
            if isinstance(actions, (dict, list)):
                for action_entry in iter_ref_entries(actions):
                    action_target = resolve_entry_file(
                        agent_base,
                        action_entry,
                        kind="actions",
                    )
                    if action_target is not None:
                        resolved["actions"].append(
                            {
                                "name": action_entry.get("name", "action"),
                                "path": str(action_target),
                                "exists": action_target.is_file(),
                            }
                        )

            skills = agent.get("agent_skills")
            if isinstance(skills, (dict, list)):
                for skill_entry in iter_ref_entries(skills):
                    skill_target = resolve_entry_file(
                        agent_base,
                        skill_entry,
                        kind="skills",
                    )
                    if skill_target is not None:
                        resolved["skills"].append(
                            {
                                "name": skill_entry.get("name", "skill"),
                                "path": str(skill_target),
                                "exists": skill_target.is_file(),
                            }
                        )

            knowledge = agent.get("knowledge")
            if isinstance(knowledge, (dict, list)):
                for knowledge_entry in iter_ref_entries(knowledge):
                    knowledge_target = resolve_entry_file(
                        agent_base,
                        knowledge_entry,
                        kind="knowledge",
                    )
                    if knowledge_target is not None:
                        resolved["knowledge"].append(
                            {
                                "name": knowledge_entry.get("name", "knowledge"),
                                "path": str(knowledge_target),
                                "exists": knowledge_target.is_file(),
                            }
                        )

    for relative in (
        "agents/adaptive-cards",
        "agents/plugins",
    ):
        directory = app_root / relative
        if directory.is_dir():
            category = (
                "adaptive_cards" if relative.endswith("adaptive-cards") else "plugins"
            )
            for path in sorted(directory.rglob("*")):
                if path.is_file():
                    resolved[category].append(
                        {
                            "name": path.name,
                            "path": str(path),
                            "exists": path.is_file(),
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
    parser.add_argument("--json", action="store_true")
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
                print(f"  {marker} {entry['name']}: {entry['path']}")

    if args.check:
        missing = [
            entry
            for entries in resolved.values()
            for entry in entries
            if not entry["exists"]
        ]
        return 1 if missing else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
