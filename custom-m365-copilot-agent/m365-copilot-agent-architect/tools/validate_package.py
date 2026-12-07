#!/usr/bin/env python3
"""Validate a source or ZIP M365 Copilot app package."""

from __future__ import annotations

import argparse
import json
import re
import stat
import struct
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = (
    PROJECT_ROOT / "appPackage" / "build" / "m365-copilot-agent-architect.zip"
)
FIXED_GUID = "f2b0b3c4-9d4a-4e22-9fbd-2cf5c1a84df1"
EXPECTED_SKILLS = {
    "requirements-clarifier",
    "manifest-author",
    "capability-designer",
    "plugin-designer",
    "skill-designer",
    "knowledge-designer",
    "package-assembler",
    "package-validator",
}

PROHIBITED_DIRS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "build",
    "dist",
}
PROHIBITED_FILES = {
    ".DS_Store",
    "Thumbs.db",
    ".gitignore",
    ".gitattributes",
}
PROHIBITED_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".tmp",
    ".log",
    ".bak",
    ".swp",
)
TEXT_SUFFIXES = {
    ".json",
    ".txt",
    ".md",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".csv",
    ".properties",
    ".py",
}
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|client[_-]?secret|password|passwd)\b\s*[:=]\s*[^\s,]{8,}"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


class FindingCollector:
    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []

    def add(self, category: str, path: str, message: str) -> None:
        self.items.append(
            {
                "category": category,
                "path": path,
                "message": message,
            }
        )


def png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def resolve_source_directory(source: Path) -> Path:
    if (source / "manifest.json").is_file():
        return source
    candidate = source / "appPackage"
    if (candidate / "manifest.json").is_file():
        return candidate
    raise FileNotFoundError(f"No appPackage manifest.json found under {source}")


def safe_relative(raw: str) -> PurePosixPath | None:
    if not isinstance(raw, str):
        return None
    value = raw.replace("\\", "/")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        return None
    return path


def iter_ref_entries(value: object) -> Iterable[dict]:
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


def frontmatter(path_name: str, text: str) -> tuple[str | None, str | None]:
    if not text.startswith("---\n"):
        return None, None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, None
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip("\"'")
    return fields.get("name"), fields.get("description")


def read_zip_source(
    source: Path,
    findings: FindingCollector,
) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    with zipfile.ZipFile(source, "r") as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) != len(set(names)):
            findings.add("archive", "archive", "ZIP contains duplicate entries")

        for info in infos:
            name = info.filename
            if name.endswith("/"):
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                findings.add("archive", name, "Symbolic-link entry is prohibited")

            pure = PurePosixPath(name.replace("\\", "/"))
            if (
                name.startswith("/")
                or "\\" in name
                or ".." in pure.parts
                or pure.is_absolute()
            ):
                findings.add("archive", name, "Unsafe or absolute ZIP entry")

            parts = pure.parts
            if any(part in PROHIBITED_DIRS for part in parts):
                findings.add("archive", name, "Source-control, cache, or build entry")
            if pure.name in PROHIBITED_FILES:
                findings.add("archive", name, "Source-control or OS metadata entry")
            if pure.suffix.lower() in PROHIBITED_SUFFIXES:
                findings.add("archive", name, "Temporary or cache file suffix")

            try:
                entries[name.replace("\\", "/")] = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                findings.add("archive", name, f"Cannot read ZIP entry: {exc}")

        try:
            bad_member = archive.testzip()
            if bad_member:
                findings.add("archive", bad_member, "ZIP CRC check failed")
        except zipfile.BadZipFile as exc:
            findings.add("archive", "archive", f"Bad ZIP: {exc}")

    return entries


def read_directory_source(
    source: Path,
    findings: FindingCollector,
) -> dict[str, bytes]:
    package_root = resolve_source_directory(source.resolve())
    entries: dict[str, bytes] = {}
    for path in sorted(package_root.rglob("*")):
        if path.is_symlink():
            findings.add(
                "source", str(path.relative_to(package_root)), "Symlinks are prohibited"
            )
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(package_root)
        pure = PurePosixPath(relative.as_posix())
        if "build" in pure.parts or "dist" in pure.parts:
            continue
        if any(part in PROHIBITED_DIRS for part in pure.parts):
            findings.add(
                "source", pure.as_posix(), "Source-control, cache, or build entry"
            )
            continue
        if pure.name in PROHIBITED_FILES:
            findings.add(
                "source", pure.as_posix(), "Source-control or OS metadata entry"
            )
            continue
        if pure.suffix.lower() in PROHIBITED_SUFFIXES:
            findings.add("source", pure.as_posix(), "Temporary or cache file suffix")
            continue
        entries[pure.as_posix()] = path.read_bytes()
    return entries


def get_root_manifest(
    entries: dict[str, bytes], findings: FindingCollector
) -> dict | None:
    data = entries.get("manifest.json")
    if data is None:
        findings.add("manifest", "manifest.json", "Root manifest.json is missing")
        return None
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        findings.add("manifest", "manifest.json", f"Invalid JSON: {exc}")
        return None
    if not isinstance(value, dict):
        findings.add("manifest", "manifest.json", "Manifest root must be a JSON object")
        return None
    return value


def check_json_syntax(entries: dict[str, bytes], findings: FindingCollector) -> None:
    for name, data in sorted(entries.items()):
        if not name.lower().endswith(".json"):
            continue
        try:
            json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.add("json", name, f"Invalid JSON: {exc}")


def check_app_manifest(
    manifest: dict,
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    manifest_id = manifest.get("id")
    if manifest_id and manifest_id != FIXED_GUID:
        findings.add(
            "manifest", "manifest.json", "Manifest GUID differs from the fixed GUID"
        )

    actions = manifest.get("actions")
    if isinstance(actions, list) and actions:
        findings.add("manifest", "manifest.json", "Live actions are prohibited")
    elif isinstance(actions, dict) and actions:
        findings.add("manifest", "manifest.json", "Live actions are prohibited")

    icons = manifest.get("icons")
    if not isinstance(icons, dict):
        findings.add("manifest", "manifest.json", "icons object is missing")
    else:
        expected = {"color": (192, 192), "outline": (32, 32)}
        for icon_name, dimensions in expected.items():
            raw = icons.get(icon_name)
            rel = safe_relative(raw) if isinstance(raw, str) else None
            if rel is None:
                findings.add("icons", icon_name, "Icon reference is missing or unsafe")
                continue
            name = rel.as_posix()
            data = entries.get(name)
            if data is None:
                findings.add("icons", name, "Icon file is missing")
                continue
            actual = png_dimensions(data)
            if actual is None:
                findings.add("icons", name, "Invalid PNG or missing IHDR")
            elif actual != dimensions:
                findings.add(
                    "icons",
                    name,
                    f"Expected {dimensions[0]}x{dimensions[1]}, "
                    f"found {actual[0]}x{actual[1]}",
                )

    localization = manifest.get("localizationInfo")
    if not isinstance(localization, dict):
        findings.add("manifest", "manifest.json", "localizationInfo is missing")
    else:
        languages = localization.get("additionalLanguages")
        if not isinstance(languages, list) or not languages:
            findings.add(
                "manifest", "manifest.json", "No localized language files declared"
            )
        else:
            for language in languages:
                if not isinstance(language, dict):
                    continue
                raw = language.get("file")
                rel = safe_relative(raw) if isinstance(raw, str) else None
                if rel is None:
                    findings.add(
                        "localization",
                        "localizationInfo",
                        "Unsafe localization reference",
                    )
                elif rel.as_posix() not in entries:
                    findings.add(
                        "localization", rel.as_posix(), "Localization file is missing"
                    )

    copilot_agents = manifest.get("copilotAgents")
    if not isinstance(copilot_agents, dict):
        findings.add("manifest", "manifest.json", "copilotAgents is missing")
        return
    declarative = copilot_agents.get("declarativeAgents")
    if not isinstance(declarative, list) or not declarative:
        findings.add("manifest", "manifest.json", "No declarative agent declared")
        return
    for agent_entry in declarative:
        if not isinstance(agent_entry, dict):
            continue
        raw = agent_entry.get("file")
        rel = safe_relative(raw) if isinstance(raw, str) else None
        if rel is None:
            findings.add(
                "manifest", "copilotAgents", "Unsafe declarative-agent reference"
            )
            continue
        agent_name = rel.as_posix()
        data = entries.get(agent_name)
        if data is None:
            findings.add("manifest", agent_name, "Declarative-agent file is missing")
            continue
        try:
            agent = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.add(
                "manifest", agent_name, f"Invalid declarative-agent JSON: {exc}"
            )
            continue
        check_agent_manifest(agent_name, agent, entries, findings)


def resolve_agent_ref(
    agent_name: str,
    raw: str,
    entries: dict[str, bytes],
    findings: FindingCollector,
    category: str,
) -> PurePosixPath | None:
    rel = safe_relative(raw)
    if rel is None:
        findings.add(category, agent_name, f"Unsafe relative reference: {raw}")
        return None
    base = PurePosixPath(agent_name).parent
    target = base.joinpath(rel)
    return target


def check_agent_manifest(
    agent_name: str,
    agent: dict,
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    agent_id = agent.get("id")
    if agent_id and agent_id != FIXED_GUID:
        findings.add("manifest", agent_name, "Agent GUID differs from the fixed GUID")

    actions = agent.get("actions")
    if isinstance(actions, list) and actions:
        findings.add("manifest", agent_name, "Live actions are prohibited")
    elif isinstance(actions, dict) and actions:
        findings.add("manifest", agent_name, "Live actions are prohibited")

    base = PurePosixPath(agent_name).parent

    instruction = agent.get("instructions")
    if isinstance(instruction, str):
        target = resolve_agent_ref(
            agent_name,
            instruction,
            entries,
            findings,
            "instructions",
        )
        if target is not None and target.as_posix() not in entries:
            findings.add(
                "instructions", target.as_posix(), "Instruction file is missing"
            )
    else:
        findings.add("manifest", agent_name, "instructions reference is missing")

    skills = agent.get("skills")
    if skills is not None:
        for item in iter_ref_entries(skills):
            raw = item.get("file") or item.get("path")
            name = item.get("name")
            if isinstance(raw, str):
                target = resolve_agent_ref(
                    agent_name,
                    raw,
                    entries,
                    findings,
                    "skills",
                )
                if target is not None and target.as_posix() not in entries:
                    findings.add(
                        "skills", target.as_posix(), "Skill reference is missing"
                    )
            elif isinstance(name, str):
                target = base / "skills" / name / "SKILL.md"
                if target.as_posix() not in entries:
                    findings.add(
                        "skills", target.as_posix(), "Skill reference is missing"
                    )

    knowledge = agent.get("knowledge")
    if knowledge is not None:
        for item in iter_ref_entries(knowledge):
            raw = item.get("file") or item.get("path")
            name = item.get("name")
            if isinstance(raw, str):
                target = resolve_agent_ref(
                    agent_name,
                    raw,
                    entries,
                    findings,
                    "knowledge",
                )
                if target is not None and target.as_posix() not in entries:
                    findings.add(
                        "knowledge", target.as_posix(), "Knowledge file is missing"
                    )
            elif isinstance(name, str):
                target = base / "knowledge" / name
                if target.as_posix() not in entries:
                    findings.add(
                        "knowledge", target.as_posix(), "Knowledge file is missing"
                    )


def check_skills(entries: dict[str, bytes], findings: FindingCollector) -> None:
    prefix = PurePosixPath("agents/skills")
    skill_dirs: set[str] = set()
    for name in entries:
        pure = PurePosixPath(name)
        if len(pure.parts) >= 4 and pure.parts[:2] == prefix.parts:
            skill_dirs.add(pure.parts[2])

    if len(skill_dirs) != 8:
        findings.add(
            "skills",
            "agents/skills",
            f"Expected exactly 8 skill directories, found {len(skill_dirs)}",
        )
    missing_names = sorted(EXPECTED_SKILLS - skill_dirs)
    extra_names = sorted(skill_dirs - EXPECTED_SKILLS)
    if missing_names:
        findings.add(
            "skills",
            "agents/skills",
            "Missing expected skills: " + ", ".join(missing_names),
        )
    if extra_names:
        findings.add(
            "skills",
            "agents/skills",
            "Unexpected skills: " + ", ".join(extra_names),
        )

    for skill_name in sorted(skill_dirs):
        skill_base = prefix / skill_name
        skill_file = skill_base / "SKILL.md"
        text_data = entries.get(skill_file.as_posix())
        if text_data is None:
            findings.add("skills", skill_file.as_posix(), "SKILL.md is missing")
            continue
        try:
            text = text_data.decode("utf-8")
        except UnicodeDecodeError as exc:
            findings.add(
                "skills", skill_file.as_posix(), f"SKILL.md is not UTF-8: {exc}"
            )
            continue
        frontmatter_name, description = frontmatter(skill_file.as_posix(), text)
        if frontmatter_name is None:
            findings.add(
                "frontmatter", skill_file.as_posix(), "Frontmatter name is missing"
            )
        elif frontmatter_name != skill_name:
            findings.add(
                "frontmatter",
                skill_file.as_posix(),
                f"Frontmatter name '{frontmatter_name}' differs from "
                f"directory '{skill_name}'",
            )
        if description is None:
            findings.add(
                "frontmatter",
                skill_file.as_posix(),
                "Frontmatter description is missing",
            )
        elif len(description) > 1024:
            findings.add(
                "frontmatter",
                skill_file.as_posix(),
                "Description exceeds 1024 characters",
            )
        if len(text_data) > 128 * 1024:
            findings.add("limits", skill_file.as_posix(), "SKILL.md exceeds 128 KiB")
        for index, line in enumerate(text.splitlines(), start=1):
            if len(line) > 240:
                findings.add(
                    "limits",
                    f"{skill_file.as_posix()}:{index}",
                    "Line exceeds 240 characters",
                )

        for name in entries:
            pure = PurePosixPath(name)
            if pure.parts[:3] == skill_base.parts:
                remainder = pure.parts[len(skill_base.parts) :]
                if len(remainder) > 3:
                    findings.add(
                        "depth",
                        name,
                        "Skill reference exceeds the allowed "
                        "three-level supporting-file depth",
                    )


def check_plugins(entries: dict[str, bytes], findings: FindingCollector) -> None:
    plugin_manifest = entries.get("agents/plugins/plugin-manifest.json")
    if plugin_manifest is not None:
        try:
            manifest = json.loads(plugin_manifest.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.add(
                "plugin", "agents/plugins/plugin-manifest.json", f"Invalid JSON: {exc}"
            )
        else:
            functions = manifest.get("functions")
            runtimes = manifest.get("runtimes")
            if functions:
                findings.add(
                    "plugin",
                    "agents/plugins/plugin-manifest.json",
                    "Live plugin functions are prohibited",
                )
            if runtimes:
                findings.add(
                    "plugin",
                    "agents/plugins/plugin-manifest.json",
                    "Live plugin runtimes are prohibited",
                )

    openapi = entries.get("agents/plugins/openapi.yaml")
    if openapi is not None:
        try:
            text = openapi.decode("utf-8")
        except UnicodeDecodeError as exc:
            findings.add(
                "plugin", "agents/plugins/openapi.yaml", f"Invalid UTF-8: {exc}"
            )
        else:
            if re.search(r"(?m)^servers\s*:", text):
                findings.add(
                    "plugin",
                    "agents/plugins/openapi.yaml",
                    "Live server declarations are prohibited",
                )
            if re.search(r"https?://[^\\s/]+", text):
                findings.add(
                    "plugin",
                    "agents/plugins/openapi.yaml",
                    "External endpoint declarations are prohibited",
                )


def check_secrets(entries: dict[str, bytes], findings: FindingCollector) -> None:
    for name, data in sorted(entries.items()):
        pure = PurePosixPath(name)
        if pure.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.add("secrets", name, "Secret-like pattern detected")
                break


def validate_source(source: str | Path) -> dict:
    path = Path(source).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    findings = FindingCollector()

    if not path.exists():
        findings.add("source", str(path), "Source does not exist")
        entries: dict[str, bytes] = {}
    elif path.is_dir():
        try:
            entries = read_directory_source(path, findings)
        except (OSError, FileNotFoundError) as exc:
            findings.add("source", str(path), str(exc))
            entries = {}
    elif path.is_file():
        if not zipfile.is_zipfile(path):
            findings.add("source", str(path), "Source is not a directory or ZIP")
            entries = {}
        else:
            try:
                entries = read_zip_source(path, findings)
            except (OSError, zipfile.BadZipFile) as exc:
                findings.add("archive", str(path), f"Cannot read ZIP: {exc}")
                entries = {}
    else:
        findings.add("source", str(path), "Unsupported source type")
        entries = {}

    if "manifest.json" not in entries:
        findings.add("manifest", "manifest.json", "Root manifest.json is missing")
        manifest = None
    else:
        manifest = get_root_manifest(entries, findings)

    check_json_syntax(entries, findings)
    if manifest is not None:
        check_app_manifest(manifest, entries, findings)
    check_skills(entries, findings)
    check_plugins(entries, findings)
    check_secrets(entries, findings)

    if "manifest.json" in entries and not zipfile.is_zipfile(path) and path.is_dir():
        pass

    return {
        "ok": not findings.items,
        "source": str(path),
        "findings": findings.items,
        "counts": {
            "files": len(entries),
            "findings": len(findings.items),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_path", nargs="?", default=None)
    parser.add_argument("--source", "-s", dest="source_option", default=None)
    parser.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON"
    )
    args = parser.parse_args()

    source = args.source_option or args.source_path or str(DEFAULT_SOURCE)
    try:
        result = validate_source(source)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        if result["ok"]:
            print(f"PASS {result['source']} ({result['counts']['files']} files)")
        else:
            print(
                f"FAIL {result['source']} " f"({result['counts']['findings']} findings)"
            )
            for finding in result["findings"]:
                print(
                    f"- [{finding['category']}] {finding['path']}: "
                    f"{finding['message']}"
                )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
