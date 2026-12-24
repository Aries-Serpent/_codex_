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
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROOT = PROJECT_ROOT.parent
CATALOG_TOOLS = CATALOG_ROOT / "tools"
if str(CATALOG_TOOLS) not in sys.path:
    sys.path.insert(0, str(CATALOG_TOOLS))
from skill_validation import (  # type: ignore[no-redef]  # noqa: E402
    SkillValidationError,
    parse_skill_markdown,
    validate_python_script_safety,
    validate_text_script_safety,
)

DEFAULT_SOURCE = PROJECT_ROOT / "appPackage" / "build" / "m365-copilot-agent-architect.zip"
FIXED_GUID = "f2b0b3c4-9d4a-4e22-9fbd-2cf5c1a84df1"
EXPECTED_SKILLS = {
    "requirements-clarifier",
    "manifest-author",
    "capability-designer",
    "standalone-import-advisor",
    "skill-designer",
    "knowledge-designer",
    "package-assembler",
    "package-validator",
}

PROHIBITED_DIRS = {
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
MAX_SKILL_INSTRUCTION_CHARS = 20_000
MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
MAX_SKILL_FILES = 350
MAX_SKILL_FILE_DEPTH = 3
MAX_SKILL_FILE_BYTES = 25 * 1024 * 1024
MAX_STANDALONE_SKILL_BYTES = 50 * 1024 * 1024
MAX_APP_PACKAGE_BYTES = 10 * 1024 * 1024
MAX_STANDALONE_DECOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_DECLARATIVE_AGENT_NAME_CHARS = 30
MAX_APP_NAME_FULL_CHARS = 100
MAX_DESCRIPTION_CHARS = 1000
MAX_INSTRUCTIONS_CHARS = 8000
MAX_CONVERSATION_STARTERS = 12
DEFAULT_RESPONSE_MODES = {"Auto", "Quick response", "Think deeper"}
MAX_APP_DESCRIPTION_SHORT_CHARS = 80
MAX_APP_DESCRIPTION_FULL_CHARS = 4000
OFFICIAL_CAPABILITY_NAMES = {
    "WebSearch",
    "GraphicArt",
    "CodeInterpreter",
    "OneDriveAndSharePoint",
    "GraphConnectors",
    "TeamsMessages",
    "EmbeddedKnowledge",
    "Email",
    "EmailActions",
    "People",
    "Meetings",
    "MeetingActions",
    "Dataverse",
    "ScenarioModels",
    "Fabric",
}
SOURCE_ONLY_DIRS = {
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "build",
    "dist",
    "ci",
    "docs",
    "evals",
    "fixtures",
    "schemas",
    "tests",
    "tools",
}
FORBIDDEN_STANDALONE_PATTERNS = (
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bASIA[0-9A-Z]{16}\b"),
    re.compile(
        r"\b(?:arn:aws[a-z-]*:|s3://|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY)\b", re.IGNORECASE
    ),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\b[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE),
    re.compile(
        r"\b(?:api[_ -]?key|apikey)\b.{0,24}\s*[:=]\s*[\"']?[A-Za-z0-9_./+=-]{12,}", re.IGNORECASE
    ),
    re.compile(r"\bbearer[_ -]?token\b.{0,24}\s*[:=]\s*[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE),
    re.compile(
        r"\bjwt\b.{0,24}\s*[:=]\s*[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}",
        re.IGNORECASE,
    ),
    re.compile(
        r"\"(?:mcp|mcp_servers|mcpServers|servers|api_plugins|apiPlugins|"
        r"live_actions|plugins|runtimes)\"\s*:\s*(?!null|(?:\[\s*\])|(?:\{\s*\}))",
        re.IGNORECASE,
    ),
)

ALLOWED_DOCUMENTATION_HOSTS = frozenset(
    {
        "developer.microsoft.com",
        "learn.microsoft.com",
        "support.microsoft.com",
        "techcommunity.microsoft.com",
        "www.microsoft.com",
        "microsoft.com",
        "example.invalid",
    }
)


def contains_forbidden_url(text: str) -> bool:
    for raw_url in re.findall(r"https?://[^\s\"'<>]+", text, flags=re.IGNORECASE):
        candidate = raw_url.rstrip(".,;)")
        try:
            parsed = urlsplit(candidate)
            host = (parsed.hostname or "").casefold().rstrip(".")
        except ValueError:
            return True
        if parsed.username or parsed.password:
            return True
        if parsed.scheme.casefold() != "https":
            return True
        if host not in ALLOWED_DOCUMENTATION_HOSTS:
            return True
    return False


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
    del path_name
    try:
        name, description, _body = parse_skill_markdown(text)
        return name, description
    except (SkillValidationError, UnicodeDecodeError):
        return None, None


def read_zip_source(
    source: Path,
    findings: FindingCollector,
) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    if source.stat().st_size > MAX_APP_PACKAGE_BYTES:
        findings.add(
            "archive",
            "archive",
            f"App package exceeds " f"{MAX_APP_PACKAGE_BYTES // (1024 * 1024)} MB",
        )
    total_size = 0
    actual_total = 0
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
            if mode and stat.S_ISCHR(mode):
                findings.add("archive", name, "Character-device entry is prohibited")
            if mode and stat.S_ISBLK(mode):
                findings.add("archive", name, "Block-device entry is prohibited")
            if mode and stat.S_ISFIFO(mode):
                findings.add("archive", name, "FIFO entry is prohibited")
            if info.flag_bits & 0x1:
                findings.add("archive", name, "Encrypted ZIP entry is prohibited")

            pure = PurePosixPath(name.replace("\\", "/"))
            if name.startswith("/") or "\\" in name or ".." in pure.parts or pure.is_absolute():
                findings.add("archive", name, "Unsafe or absolute ZIP entry")

            parts = pure.parts
            if any(part in SOURCE_ONLY_DIRS for part in parts):
                findings.add("archive", name, "Source-control, cache, or build entry")
            if pure.name in PROHIBITED_FILES:
                findings.add("archive", name, "Source-control or OS metadata entry")
            if pure.suffix.lower() in PROHIBITED_SUFFIXES:
                findings.add("archive", name, "Temporary or cache file suffix")
            if info.file_size > MAX_SKILL_FILE_BYTES:
                findings.add(
                    "archive",
                    name,
                    f"ZIP entry exceeds " f"{MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB",
                )
            total_size += info.file_size
            if total_size > 128 * 1024 * 1024:
                findings.add("archive", "archive", "ZIP decompressed size is excessive")

            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                findings.add("archive", name, f"Cannot read ZIP entry: {exc}")
            else:
                actual_total += len(data)
                if actual_total > MAX_STANDALONE_DECOMPRESSED_BYTES:
                    findings.add(
                        "archive",
                        "archive",
                        "ZIP decompressed size exceeds "
                        f"{MAX_STANDALONE_DECOMPRESSED_BYTES // (1024 * 1024)} MB "
                        "after decompression",
                    )
                entries[name.replace("\\", "/")] = data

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
    total_size = 0
    for path in sorted(package_root.rglob("*")):
        if path.is_symlink():
            findings.add("source", str(path.relative_to(package_root)), "Symlinks are prohibited")
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(package_root)
        pure = PurePosixPath(relative.as_posix())
        if "build" in pure.parts or "dist" in pure.parts:
            continue
        if "__pycache__" in pure.parts:
            continue
        if any(
            part
            in {
                ".mypy_cache",
                ".pytest_cache",
                ".ruff_cache",
                ".venv",
                "venv",
                "node_modules",
            }
            for part in pure.parts
        ):
            continue
        if any(part in SOURCE_ONLY_DIRS for part in pure.parts):
            findings.add("source", pure.as_posix(), "Source-control, cache, or build entry")
            continue
        if pure.name in PROHIBITED_FILES:
            findings.add("source", pure.as_posix(), "Source-control or OS metadata entry")
            continue
        if pure.suffix.lower() in PROHIBITED_SUFFIXES:
            findings.add("source", pure.as_posix(), "Temporary or cache file suffix")
            continue
        data = path.read_bytes()
        if len(data) > MAX_SKILL_FILE_BYTES:
            findings.add(
                "source",
                pure.as_posix(),
                f"File exceeds " f"{MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB",
            )
        total_size += len(data)
        if total_size > MAX_APP_PACKAGE_BYTES:
            findings.add(
                "source",
                "appPackage",
                f"App-package source exceeds " f"{MAX_APP_PACKAGE_BYTES // (1024 * 1024)} MB",
            )
        entries[pure.as_posix()] = data
    return entries


def get_root_manifest(entries: dict[str, bytes], findings: FindingCollector) -> dict | None:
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
    if manifest.get("manifestVersion") != "1.19":
        findings.add(
            "manifest",
            "manifest.json",
            "manifestVersion must be 1.19",
        )
    manifest_id = manifest.get("id")
    if manifest_id and manifest_id != FIXED_GUID:
        findings.add("manifest", "manifest.json", "Manifest GUID differs from the fixed GUID")

    name = manifest.get("name")
    if not isinstance(name, dict):
        findings.add("manifest", "manifest.json", "name object is missing")
    else:
        short = name.get("short")
        full = name.get("full")
        if not isinstance(short, str) or len(short) > 30:
            findings.add(
                "manifest",
                "manifest.json",
                "App manifest short name must be a string of 30 characters or fewer",
            )
        if not isinstance(full, str) or len(full) > MAX_APP_NAME_FULL_CHARS:
            findings.add(
                "manifest",
                "manifest.json",
                f"App manifest full name must be {MAX_APP_NAME_FULL_CHARS} characters or fewer",
            )

    description = manifest.get("description")
    if not isinstance(description, dict):
        findings.add("manifest", "manifest.json", "description object is missing")
    else:
        short = description.get("short")
        full = description.get("full")
        if not isinstance(short, str) or len(short) > MAX_APP_DESCRIPTION_SHORT_CHARS:
            findings.add(
                "manifest",
                "manifest.json",
                f"App manifest short description must be {MAX_APP_DESCRIPTION_SHORT_CHARS} characters or fewer",
            )
        if not isinstance(full, str) or len(full) > MAX_APP_DESCRIPTION_FULL_CHARS:
            findings.add(
                "manifest",
                "manifest.json",
                f"App manifest full description must be {MAX_APP_DESCRIPTION_FULL_CHARS} characters or fewer",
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
                    f"Expected {dimensions[0]}x{dimensions[1]}, " f"found {actual[0]}x{actual[1]}",
                )

    localization = manifest.get("localizationInfo")
    if not isinstance(localization, dict):
        findings.add("manifest", "manifest.json", "localizationInfo is missing")
    else:
        languages = localization.get("additionalLanguages")
        if not isinstance(languages, list) or not languages:
            findings.add("manifest", "manifest.json", "No localized language files declared")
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
                    findings.add("localization", rel.as_posix(), "Localization file is missing")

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
            findings.add("manifest", "copilotAgents", "Unsafe declarative-agent reference")
            continue
        agent_name = rel.as_posix()
        data = entries.get(agent_name)
        if data is None:
            findings.add("manifest", agent_name, "Declarative-agent file is missing")
            continue
        try:
            agent = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.add("manifest", agent_name, f"Invalid declarative-agent JSON: {exc}")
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


def check_capabilities(
    agent_name: str,
    agent: dict,
    findings: FindingCollector,
) -> None:
    capabilities = agent.get("capabilities")
    if not isinstance(capabilities, list):
        findings.add(
            "capabilities",
            agent_name,
            "capabilities must be a v1.9 capability object array",
        )
        return
    names: list[str] = []
    for index, capability in enumerate(capabilities, start=1):
        if not isinstance(capability, dict):
            findings.add(
                "capabilities",
                agent_name,
                f"Capability {index} must be an object",
            )
            continue
        name = capability.get("name")
        if not isinstance(name, str) or not name:
            findings.add(
                "capabilities",
                agent_name,
                f"Capability {index} name is missing",
            )
            continue
        if name not in OFFICIAL_CAPABILITY_NAMES:
            findings.add(
                "capabilities",
                agent_name,
                f"Unknown or unsupported v1.9 capability name: {name}",
            )
            continue
        if name in names:
            findings.add(
                "capabilities",
                agent_name,
                f"Duplicate capability declaration: {name}",
            )
        names.append(name)

        prohibited_keys = {
            "action",
            "actions",
            "api",
            "api_plugin",
            "auth",
            "credential",
            "credentials",
            "endpoint",
            "mcp",
            "mcp_servers",
            "runtime",
            "server",
            "servers",
            "secret",
            "token",
        }
        if prohibited_keys & set(capability):
            findings.add(
                "capabilities",
                agent_name,
                f"Capability {name} contains prohibited live or credential fields",
            )
        if name in {"CodeInterpreter", "GraphicArt"}:
            if set(capability) != {"name"}:
                findings.add(
                    "capabilities",
                    agent_name,
                    f"{name} must contain only the name property",
                )
        if name == "ScenarioModels":
            findings.add(
                "capabilities",
                agent_name,
                "ScenarioModels requires a verified host model ID and is omitted by default",
            )
        if name in {
            "Dataverse",
            "GraphConnectors",
            "TeamsMessages",
            "Email",
            "EmailActions",
            "Meetings",
            "MeetingActions",
            "Fabric",
        }:
            findings.add(
                "capabilities",
                agent_name,
                f"{name} is tenant-dependent and must not be a static package assumption",
            )
        for key, value in capability.items():
            serialized = json.dumps(value, sort_keys=True)
            if re.search(r"https?://", serialized, re.IGNORECASE):
                findings.add(
                    "capabilities",
                    agent_name,
                    f"Capability {name} contains an external endpoint",
                )

    if "CodeInterpreter" not in names:
        findings.add(
            "capabilities",
            agent_name,
            "CodeInterpreter capability is required for package and artifact analysis",
        )


def check_agent_manifest(
    agent_name: str,
    agent: dict,
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    schema = agent.get("$schema")
    if not isinstance(schema, str) or "/v1.9/" not in schema:
        findings.add("manifest", agent_name, "Declarative agent $schema must be v1.9")
    if agent.get("version") != "v1.9":
        findings.add("manifest", agent_name, "Declarative agent version must be v1.9")

    agent_id = agent.get("id")
    if agent_id and agent_id != FIXED_GUID:
        findings.add("manifest", agent_name, "Agent GUID differs from the fixed GUID")

    name = agent.get("name")
    if not isinstance(name, str) or not name.strip():
        findings.add("manifest", agent_name, "Declarative-agent name is missing")
    elif len(name) > MAX_DECLARATIVE_AGENT_NAME_CHARS:
        findings.add(
            "manifest",
            agent_name,
            f"Declarative-agent name exceeds " f"{MAX_DECLARATIVE_AGENT_NAME_CHARS} characters",
        )

    description = agent.get("description")
    if not isinstance(description, str) or not description.strip():
        findings.add("manifest", agent_name, "Declarative-agent description is missing")
    elif len(description) > MAX_DESCRIPTION_CHARS:
        findings.add(
            "manifest",
            agent_name,
            f"Declarative-agent description exceeds " f"{MAX_DESCRIPTION_CHARS:,} characters",
        )

    actions = agent.get("actions")
    if isinstance(actions, list) and actions:
        findings.add("manifest", agent_name, "Live actions are prohibited")
    elif isinstance(actions, dict) and actions:
        findings.add("manifest", agent_name, "Live actions are prohibited")
    check_capabilities(agent_name, agent, findings)

    base = PurePosixPath(agent_name).parent

    instruction = agent.get("instructions")
    if isinstance(instruction, str):
        if len(instruction) > MAX_INSTRUCTIONS_CHARS:
            findings.add(
                "instructions",
                agent_name,
                f"Instructions exceed " f"{MAX_INSTRUCTIONS_CHARS:,} characters",
            )
        if instruction.startswith("$[file("):
            match = re.fullmatch(
                r"\$\[file\(\s*['\"]([^'\"]+)['\"]\s*\)\]",
                instruction,
            )
            if match:
                instruction_relative = safe_relative(match.group(1))
                if instruction_relative is None:
                    findings.add(
                        "instructions",
                        agent_name,
                        "Instruction reference is unsafe",
                    )
                else:
                    target = base / instruction_relative
                    if target.as_posix() not in entries:
                        findings.add(
                            "instructions",
                            target.as_posix(),
                            "Instruction file is missing",
                        )
        elif instruction.endswith(".txt"):
            instruction_relative = safe_relative(instruction)
            if instruction_relative is None:
                findings.add(
                    "instructions",
                    agent_name,
                    "Instruction reference is unsafe",
                )
            else:
                target = base / instruction_relative
                if target.as_posix() not in entries:
                    findings.add(
                        "instructions",
                        target.as_posix(),
                        "Instruction file is missing",
                    )
    else:
        if "instructions" in agent:
            findings.add("manifest", agent_name, "instructions reference is invalid")

    behavior = agent.get("behavior_overrides")
    if behavior is not None:
        if not isinstance(behavior, dict):
            findings.add("manifest", agent_name, "behavior_overrides must be an object")
        else:
            mode = behavior.get("default_response_mode")
            if "default_response_mode" not in behavior:
                findings.add(
                    "manifest",
                    agent_name,
                    "behavior_overrides.default_response_mode is missing",
                )
            elif mode not in DEFAULT_RESPONSE_MODES:
                findings.add(
                    "manifest",
                    agent_name,
                    "default_response_mode must be Auto, Quick response, or Think deeper",
                )

    skills = agent.get("agent_skills")
    if skills is None:
        findings.add("skills", agent_name, "Exactly eight agent_skills entries must be declared")
    else:
        if not isinstance(skills, list):
            findings.add("skills", agent_name, "agent_skills must be an array")
        elif len(skills) != 8:
            findings.add(
                "skills", agent_name, "Exactly eight agent_skills entries must be declared"
            )
        else:
            for item in iter_ref_entries(skills):
                folder = item.get("folder")
                if not isinstance(folder, str):
                    findings.add("skills", agent_name, "Skill folder is missing")
                    continue
                folder_relative = safe_relative(folder)
                if folder_relative is None:
                    findings.add("skills", agent_name, "Skill folder is unsafe")
                    continue
                target = base / folder_relative / "SKILL.md"
                if target.as_posix() not in entries:
                    findings.add("skills", target.as_posix(), "Skill reference is missing")

    starters = agent.get("conversation_starters")
    if not isinstance(starters, list):
        findings.add(
            "manifest",
            agent_name,
            "conversation_starters must be an array",
        )
    elif len(starters) > MAX_CONVERSATION_STARTERS:
        findings.add(
            "manifest",
            agent_name,
            f"conversation_starters exceeds " f"{MAX_CONVERSATION_STARTERS} suggestions",
        )


def check_standalone_text(
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    for name, data in sorted(entries.items()):
        pure = PurePosixPath(name)
        if pure.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if pure.suffix.lower() == ".py":
            try:
                validate_python_script_safety(name, text)
            except SkillValidationError as exc:
                findings.add("script", name, str(exc))
        for pattern in FORBIDDEN_STANDALONE_PATTERNS:
            if pattern.search(text):
                findings.add(
                    "standalone",
                    name,
                    "External-source, credential, or private-access reference is prohibited",
                )
                break
        if contains_forbidden_url(text):
            findings.add(
                "standalone",
                name,
                "External-source, credential, or private-access reference is prohibited",
            )
        if pure.suffix.lower() in {
            ".js",
            ".mjs",
            ".cjs",
            ".ts",
            ".mts",
            ".sh",
            ".bash",
            ".ps1",
        }:
            try:
                validate_text_script_safety(name, text)
            except SkillValidationError as exc:
                findings.add("script", name, str(exc))


def check_standalone_skill(
    findings: FindingCollector,
) -> None:
    skill_zip = PROJECT_ROOT / "dist" / "manifest-author.skill.zip"
    if not skill_zip.is_file():
        findings.add(
            "standalone-skill",
            str(skill_zip),
            "Standalone skill ZIP is missing",
        )
        return
    if skill_zip.stat().st_size > MAX_STANDALONE_SKILL_BYTES:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            f"Standalone skill ZIP exceeds {MAX_STANDALONE_SKILL_BYTES // (1024 * 1024)} MB",
        )
    try:
        with zipfile.ZipFile(skill_zip, "r") as archive:
            entries: dict[str, bytes] = {}
            names: list[str] = []
            for info in archive.infolist():
                if info.filename.endswith("/"):
                    continue
                names.append(info.filename)
                pure = PurePosixPath(info.filename)
                if info.filename.startswith("/") or "\\" in info.filename or ".." in pure.parts:
                    findings.add(
                        "standalone-skill",
                        info.filename,
                        "Unsafe standalone skill ZIP entry",
                    )
                if info.flag_bits & 0x1:
                    findings.add(
                        "standalone-skill",
                        info.filename,
                        "Encrypted standalone skill ZIP entry",
                    )
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    findings.add(
                        "standalone-skill",
                        info.filename,
                        "Symlink standalone skill ZIP entry",
                    )
                entries[info.filename] = archive.read(info)
            if len(names) != len(set(names)):
                findings.add(
                    "standalone-skill",
                    str(skill_zip),
                    "Standalone skill ZIP contains duplicate entries",
                )
            bad_member = archive.testzip()
            if bad_member:
                findings.add(
                    "standalone-skill",
                    bad_member,
                    "Standalone skill ZIP CRC check failed",
                )
    except (OSError, zipfile.BadZipFile) as exc:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            f"Unsafe or invalid standalone skill ZIP: {exc}",
        )
        return
    if "SKILL.md" not in entries:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            "Standalone skill ZIP must contain root SKILL.md",
        )
    if len(entries) > MAX_SKILL_FILES:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            f"Standalone skill exceeds {MAX_SKILL_FILES} files",
        )
    skill_markdown_count = sum(1 for name in entries if name.rsplit("/", 1)[-1] == "SKILL.md")
    if skill_markdown_count != 1:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            "Standalone skill ZIP must contain exactly one SKILL.md",
        )
    if "SKILL.md" not in entries:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            "SKILL.md must be at the archive root",
        )
    check_standalone_text(entries, findings)
    total_decompressed_size = 0
    for name, data in sorted(entries.items()):
        pure = PurePosixPath(name)
        total_decompressed_size += len(data)
        if total_decompressed_size > MAX_STANDALONE_DECOMPRESSED_BYTES:
            findings.add(
                "standalone-skill",
                name,
                f"Standalone skill decompressed size exceeds "
                f"{MAX_STANDALONE_DECOMPRESSED_BYTES // (1024 * 1024)} MB",
            )
        if len(data) > MAX_SKILL_FILE_BYTES:
            findings.add(
                "standalone-skill",
                name,
                f"Standalone skill file exceeds {MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB",
            )
        if len(pure.parts) > 1 + MAX_SKILL_FILE_DEPTH:
            findings.add(
                "standalone-skill",
                name,
                f"Standalone skill exceeds {MAX_SKILL_FILE_DEPTH}-level directory depth",
            )
        if name == "SKILL.md":
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            try:
                skill_name, description, body = parse_skill_markdown(text)
            except SkillValidationError as exc:
                skill_name = None
                body = ""
                findings.add("standalone-skill", name, str(exc))
            if skill_name is not None and len(body) >= MAX_SKILL_INSTRUCTION_CHARS:
                findings.add(
                    "standalone-skill",
                    name,
                    f"SKILL.md instruction body must be under "
                    f"{MAX_SKILL_INSTRUCTION_CHARS:,} characters",
                )


def check_skills(entries: dict[str, bytes], findings: FindingCollector) -> None:
    prefix = PurePosixPath("agents/skills")
    skill_dirs: set[str] = set()
    skill_files = [name for name in entries if name.startswith(prefix.as_posix() + "/")]
    if len(skill_files) > MAX_SKILL_FILES:
        findings.add(
            "limits",
            prefix.as_posix(),
            f"Skill resources exceed {MAX_SKILL_FILES} files",
        )
    for name, data in sorted(entries.items()):
        if len(data) > MAX_SKILL_FILE_BYTES:
            findings.add(
                "limits",
                name,
                f"File exceeds {MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB",
            )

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
            findings.add("skills", skill_file.as_posix(), f"SKILL.md is not UTF-8: {exc}")
            continue
        try:
            frontmatter_name, description, body = parse_skill_markdown(text)
        except SkillValidationError as exc:
            findings.add("frontmatter", skill_file.as_posix(), str(exc))
            frontmatter_name = None
            description = None
            body = ""
        except UnicodeDecodeError as exc:
            findings.add("frontmatter", skill_file.as_posix(), f"SKILL.md is not UTF-8: {exc}")
            continue
        if frontmatter_name is None:
            findings.add("frontmatter", skill_file.as_posix(), "Frontmatter name is missing")
        elif frontmatter_name != skill_name:
            findings.add(
                "frontmatter",
                skill_file.as_posix(),
                f"Frontmatter name '{frontmatter_name}' differs from " f"directory '{skill_name}'",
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
        if len(body) >= MAX_SKILL_INSTRUCTION_CHARS:
            findings.add(
                "limits",
                skill_file.as_posix(),
                f"SKILL.md instruction body must be under "
                f"{MAX_SKILL_INSTRUCTION_CHARS:,} characters",
            )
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
                if len(remainder) > MAX_SKILL_FILE_DEPTH:
                    findings.add(
                        "depth",
                        name,
                        "Skill reference exceeds the allowed "
                        f"{MAX_SKILL_FILE_DEPTH}-level supporting-file depth",
                    )
                if pure.suffix.lower() == ".py":
                    data = entries[name]
                    try:
                        text = data.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        findings.add("script", name, f"Python skill script is not UTF-8: {exc}")
                    else:
                        try:
                            validate_python_script_safety(name, text)
                        except SkillValidationError as exc:
                            findings.add("script", name, str(exc))
                elif pure.suffix.lower() in {
                    ".js",
                    ".mjs",
                    ".cjs",
                    ".ts",
                    ".mts",
                    ".sh",
                    ".bash",
                    ".ps1",
                }:
                    try:
                        validate_text_script_safety(name, text)
                    except SkillValidationError as exc:
                        findings.add("script", name, str(exc))

    plugin_manifest = entries.get("agents/plugins/plugin-manifest.json")
    if plugin_manifest is not None:
        try:
            manifest = json.loads(plugin_manifest.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.add("plugin", "agents/plugins/plugin-manifest.json", f"Invalid JSON: {exc}")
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
            findings.add("plugin", "agents/plugins/openapi.yaml", f"Invalid UTF-8: {exc}")
        else:
            if re.search(r"https?://[^\\s/]+", text):
                findings.add(
                    "plugin",
                    "agents/plugins/openapi.yaml",
                    "External endpoint declarations are prohibited",
                )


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
    check_standalone_text(entries, findings)
    check_standalone_skill(findings)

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
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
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
            print(f"FAIL {result['source']} " f"({result['counts']['findings']} findings)")
            for finding in result["findings"]:
                print(f"- [{finding['category']}] {finding['path']}: " f"{finding['message']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
