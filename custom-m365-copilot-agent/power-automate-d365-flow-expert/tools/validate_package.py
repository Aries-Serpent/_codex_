#!/usr/bin/env python3
"""Validate source or ZIP packages and exercise local parser fixtures."""

from __future__ import annotations

import argparse
import json
import re
import struct
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

try:
    from .analyze_flow_package import analyze_package, read_safe_zip
except ImportError:
    from analyze_flow_package import (  # type: ignore[no-redef]
        analyze_package,
        read_safe_zip,
    )

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = PROJECT_ROOT / "appPackage" / "build" / "power-automate-d365-flow-expert.zip"
FIXED_GUID = "8cb03b18-6e8d-4d8a-b5e6-9130f47d7c24"
EXPECTED_SKILLS = {
    "zip-solution-inspector",
    "flow-definition-parser",
    "mermaid-flow-designer",
    "d365-customer-service-advisor",
    "connection-and-environment-mapper",
    "solution-dependency-reviewer",
    "flow-improvement-reviewer",
    "deployment-validation-guide",
}
MAX_SKILL_INSTRUCTION_CHARS = 20_000
MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
MAX_SKILL_FILES = 350
MAX_SKILL_FILE_DEPTH = 3
MAX_SKILL_FILE_BYTES = 25 * 1024 * 1024
MAX_STANDALONE_SKILL_BYTES = 50 * 1024 * 1024
MAX_APP_PACKAGE_BYTES = 10 * 1024 * 1024
MAX_DECLARATIVE_AGENT_NAME_CHARS = 30
MAX_APP_NAME_FULL_CHARS = 100
MAX_DESCRIPTION_CHARS = 1000
MAX_INSTRUCTIONS_CHARS = 8000
MAX_CONVERSATION_STARTERS = 6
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
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".mts",
    ".sh",
    ".bash",
}
FORBIDDEN_STANDALONE_PATTERNS = (
    re.compile(
        r"(?:_" + "co" + "dex" + "_|" + "Aries" + "[- ]" + "Serpent)",
        re.IGNORECASE,
    ),
    re.compile(r"github\.com", re.IGNORECASE),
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
        r"https?://(?!(?:developer\.microsoft\.com|example\.invalid))" r"[A-Za-z0-9]",
        re.IGNORECASE,
    ),
    re.compile(
        r"\"(?:mcp|mcp_servers|mcpServers|servers|api_plugins|apiPlugins|"
        r"live_actions|plugins|runtimes)\"\s*:\s*(?!null|(?:\[\s*\])|(?:\{\s*\}))",
        re.IGNORECASE,
    ),
)
FORBIDDEN_SCRIPT_PATTERNS = (
    re.compile(r"\b(?:urllib|urllib3|requests|http\.client|socket)\b", re.IGNORECASE),
    re.compile(r"\b(?:subprocess|os\.system|os\.popen)\b", re.IGNORECASE),
    re.compile(r"\b(?:pip|pypi)\b.{0,30}\b(?:install|download)\b", re.IGNORECASE),
    re.compile(r"\b(?:npm|pnpm|yarn)\b.{0,30}\b(?:install|add|fetch)\b", re.IGNORECASE),
    re.compile(r"\b(?:curl|wget|Invoke-WebRequest)\b", re.IGNORECASE),
    re.compile(r"\b(?:fetch|XMLHttpRequest)\b\s*\(", re.IGNORECASE),
    re.compile(r"\b(?:exec|eval)\s*\(", re.IGNORECASE),
    re.compile(r"\b(?:child_process|importlib)\b", re.IGNORECASE),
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
    return struct.unpack(">II", data[16:24])


def resolve_source_directory(source: Path) -> Path:
    source = source.resolve()
    if (source / "manifest.json").is_file():
        return source
    candidate = source / "appPackage"
    if (candidate / "manifest.json").is_file():
        return candidate
    raise FileNotFoundError(f"No appPackage manifest.json found under {source}")


def read_directory_entries(
    source: Path,
    findings: FindingCollector,
) -> dict[str, bytes]:
    package_root = resolve_source_directory(source)
    entries: dict[str, bytes] = {}
    total_size = 0
    for path in sorted(package_root.rglob("*")):
        if path.is_symlink():
            findings.add(
                "source",
                str(path.relative_to(package_root)),
                "Symlinks are prohibited",
            )
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(package_root)
        pure = PurePosixPath(relative.as_posix())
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
        if any(
            part
            in {
                ".git",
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
                "templates",
                "tests",
                "tools",
            }
            for part in pure.parts
        ) and pure.parts[:2] != ("agents", "skills"):
            if pure.parts[:2] != ("agents", "skills"):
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


def read_source_entries(
    source: Path,
    findings: FindingCollector,
) -> dict[str, bytes]:
    source = source.resolve()
    if source.is_dir():
        return read_directory_entries(source, findings)
    if not source.is_file():
        findings.add("source", str(source), "Source or ZIP not found")
        return {}
    if zipfile.is_zipfile(source):
        if source.stat().st_size > MAX_APP_PACKAGE_BYTES:
            findings.add(
                "archive",
                str(source),
                f"App package exceeds " f"{MAX_APP_PACKAGE_BYTES // (1024 * 1024)} MB",
            )
        try:
            return read_safe_zip(source)
        except (
            ValueError,
            OSError,
            zipfile.BadZipFile,
            RuntimeError,
        ) as exc:
            findings.add("archive", str(source), f"Unsafe or invalid ZIP: {exc}")
            return {}
    if source.suffix.lower() == ".json":
        return {"manifest.json": source.read_bytes()}
    findings.add(
        "source",
        str(source),
        "Source must be appPackage, a project directory, or a ZIP",
    )
    return {}


def load_json_entry(
    entries: dict[str, bytes],
    name: str,
) -> dict[str, object] | None:
    data = entries.get(name)
    if data is None:
        return None
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def frontmatter(path_name: str, text: str) -> tuple[str | None, str | None]:
    del path_name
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


def check_json_syntax(
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    for name, data in sorted(entries.items()):
        if not name.lower().endswith(".json"):
            continue
        try:
            json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            findings.add("json", name, f"Invalid JSON: {exc}")


def check_skill_limits(
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    prefix = PurePosixPath("agents/skills")
    skill_files = [name for name in entries if name.startswith(prefix.as_posix() + "/")]
    if len(skill_files) > MAX_SKILL_FILES:
        findings.add(
            "limits",
            prefix.as_posix(),
            f"Skill resources exceed {MAX_SKILL_FILES} files",
        )

    for name, data in sorted(entries.items()):
        pure = PurePosixPath(name)
        if any(
            part
            in {
                ".git",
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
                "templates",
                "tests",
                "tools",
            }
            for part in pure.parts
        ):
            findings.add(
                "archive",
                name,
                "Source-control, test, build, cache, or source-only entry",
            )
        if pure.suffix.lower() in TEXT_SUFFIXES:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = ""
            for pattern in FORBIDDEN_STANDALONE_PATTERNS:
                if pattern.search(text):
                    findings.add(
                        "standalone",
                        name,
                        "Repository, credential, or private-access reference is prohibited",
                    )
                    break
            if pure.suffix.lower() in {
                ".py",
                ".js",
                ".mjs",
                ".cjs",
                ".ts",
                ".mts",
                ".sh",
                ".bash",
                ".ps1",
            }:
                for pattern in FORBIDDEN_SCRIPT_PATTERNS:
                    if pattern.search(text):
                        findings.add(
                            "script",
                            name,
                            "Network, package-install, shell, or dynamic-dependency "
                            "behavior is prohibited",
                        )
                        break
        if len(data) > MAX_SKILL_FILE_BYTES:
            findings.add(
                "limits",
                name,
                f"File exceeds {MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB",
            )
        if pure.parts[:2] == prefix.parts and len(pure.parts) > 3:
            remainder = pure.parts[3:]
            if len(remainder) > MAX_SKILL_FILE_DEPTH:
                findings.add(
                    "depth",
                    name,
                    f"Skill reference exceeds the allowed {MAX_SKILL_FILE_DEPTH}-level "
                    "supporting-file depth",
                )

        if pure.name == "SKILL.md" and pure.parts[:2] == prefix.parts:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if len(text) > MAX_SKILL_INSTRUCTION_CHARS:
                findings.add(
                    "limits",
                    name,
                    f"SKILL.md exceeds {MAX_SKILL_INSTRUCTION_CHARS:,} characters",
                )


def check_app_manifest(
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> dict[str, object] | None:
    manifest = load_json_entry(entries, "manifest.json")
    if manifest is None:
        findings.add(
            "manifest",
            "manifest.json",
            "Root manifest.json is missing or invalid",
        )
        return None

    schema = manifest.get("$schema")
    if not isinstance(schema, str) or "MicrosoftTeams.schema.json" not in schema:
        findings.add(
            "manifest",
            "manifest.json",
            "App manifest $schema should be the Teams/M365 app manifest schema",
        )
    if manifest.get("manifestVersion") != "1.19":
        findings.add(
            "manifest",
            "manifest.json",
            "manifestVersion must be 1.19",
        )
    if manifest.get("id") != FIXED_GUID:
        findings.add(
            "manifest",
            "manifest.json",
            f"id must be fixed GUID {FIXED_GUID}",
        )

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
                f"App manifest full name must be " f"{MAX_APP_NAME_FULL_CHARS} characters or fewer",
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
                f"App manifest short description must be "
                f"{MAX_APP_DESCRIPTION_SHORT_CHARS} characters or fewer",
            )
        if not isinstance(full, str) or len(full) > MAX_APP_DESCRIPTION_FULL_CHARS:
            findings.add(
                "manifest",
                "manifest.json",
                f"App manifest full description must be "
                f"{MAX_APP_DESCRIPTION_FULL_CHARS} characters or fewer",
            )

    icons = manifest.get("icons")
    if not isinstance(icons, dict):
        findings.add(
            "manifest",
            "manifest.json",
            "icons must contain color and outline paths",
        )
    else:
        expected = {"color": (192, 192), "outline": (32, 32)}
        for icon_name, dimensions in expected.items():
            raw = icons.get(icon_name)
            if not isinstance(raw, str):
                findings.add("manifest", icon_name, "Icon path is missing")
                continue
            data = entries.get(raw)
            if data is None:
                findings.add("manifest", raw, "Icon file is missing")
                continue
            actual = png_dimensions(data)
            if actual != dimensions:
                findings.add(
                    "manifest",
                    raw,
                    f"Icon dimensions must be {dimensions[0]}x{dimensions[1]}",
                )

    localization = manifest.get("localizationInfo")
    if not isinstance(localization, dict):
        findings.add(
            "manifest",
            "manifest.json",
            "localizationInfo is missing",
        )
    else:
        languages = localization.get("additionalLanguages")
        if not isinstance(languages, list):
            findings.add(
                "manifest",
                "localizationInfo",
                "additionalLanguages must be a list",
            )
        else:
            for language in languages:
                if not isinstance(language, dict):
                    continue
                raw = language.get("file")
                if isinstance(raw, str) and raw not in entries:
                    findings.add(
                        "manifest",
                        raw,
                        "Localized resource file is missing",
                    )

    return manifest


def check_capabilities(
    agent_name: str,
    agent: dict[str, object],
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
                "ScenarioModels requires tenant-approved model IDs and is omitted by default",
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
        serialized = json.dumps(capability, sort_keys=True)
        if re.search(r"https?://", serialized, re.IGNORECASE):
            findings.add(
                "capabilities",
                agent_name,
                f"Capability {name} contains an external endpoint",
            )


def check_declarative_manifest(
    entries: dict[str, bytes],
    manifest: dict[str, object],
    findings: FindingCollector,
) -> dict[str, object] | None:
    copilot_agents = manifest.get("copilotAgents")
    if not isinstance(copilot_agents, dict):
        findings.add(
            "agent",
            "manifest.json",
            "copilotAgents.declarativeAgents is missing",
        )
        return None
    declarative = copilot_agents.get("declarativeAgents")
    if not isinstance(declarative, list) or len(declarative) != 1:
        findings.add(
            "agent",
            "manifest.json",
            "Exactly one declarative agent must be declared",
        )
        return None
    entry = declarative[0]
    if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
        findings.add(
            "agent",
            "manifest.json",
            "Declarative agent file reference is missing",
        )
        return None

    agent_name = entry["file"]
    agent = load_json_entry(entries, agent_name)
    if agent is None:
        findings.add(
            "agent",
            agent_name,
            "Declarative agent manifest is missing or invalid",
        )
        return None

    schema = agent.get("$schema")
    if not isinstance(schema, str) or "/v1.9/" not in schema:
        findings.add(
            "agent",
            agent_name,
            "Declarative agent $schema must be v1.9",
        )
    if agent.get("version") != "v1.9":
        findings.add(
            "agent",
            agent_name,
            "Declarative agent version must be v1.9",
        )
    if agent.get("id") != FIXED_GUID:
        findings.add(
            "agent",
            agent_name,
            f"Declarative agent id must be fixed GUID {FIXED_GUID}",
        )
    name = agent.get("name")
    if not isinstance(name, str) or not name.strip():
        findings.add("agent", agent_name, "Declarative-agent name is missing")
    elif len(name) > MAX_DECLARATIVE_AGENT_NAME_CHARS:
        findings.add(
            "agent",
            agent_name,
            f"Declarative-agent name exceeds " f"{MAX_DECLARATIVE_AGENT_NAME_CHARS} characters",
        )

    description = agent.get("description")
    if not isinstance(description, str) or not description.strip():
        findings.add(
            "agent",
            agent_name,
            "Declarative-agent description is missing",
        )
    elif len(description) > MAX_DESCRIPTION_CHARS:
        findings.add(
            "agent",
            agent_name,
            f"Declarative-agent description exceeds " f"{MAX_DESCRIPTION_CHARS:,} characters",
        )
    check_capabilities(agent_name, agent, findings)

    instructions = agent.get("instructions")
    if isinstance(instructions, str):
        instruction_match = re.fullmatch(
            r"\$\[file\(\s*['\"]([^'\"]+)['\"]\s*\)\]",
            instructions.strip(),
        )
        if instruction_match:
            instruction_name = instruction_match.group(1)
            instruction = entries.get(str(PurePosixPath("agents") / instruction_name))
            if instruction is None:
                findings.add(
                    "agent",
                    instruction_name,
                    "Instruction macro target is missing",
                )
            else:
                try:
                    text = instruction.decode("utf-8")
                except UnicodeDecodeError:
                    text = ""
                if len(text) > MAX_INSTRUCTIONS_CHARS:
                    findings.add(
                        "agent",
                        instruction_name,
                        "Instructions must be under 8000 characters",
                    )
        else:
            if "$[file(" in instructions:
                findings.add(
                    "agent",
                    agent_name,
                    "Unresolved instruction macro remains in deployed manifest",
                )
            if len(instructions) > MAX_INSTRUCTIONS_CHARS:
                findings.add(
                    "agent",
                    agent_name,
                    "Inlined instructions must be under 8000 characters",
                )
    else:
        findings.add(
            "agent",
            agent_name,
            "instructions must be a string",
        )

    if "actions" in agent and agent.get("actions") not in (None, []):
        findings.add(
            "agent",
            agent_name,
            "Live actions are prohibited",
        )

    skills = agent.get("agent_skills")
    if not isinstance(skills, list):
        findings.add(
            "agent",
            agent_name,
            "Exactly eight agent_skills entries must be declared",
        )
    else:
        if len(skills) != 8:
            findings.add(
                "agent",
                agent_name,
                "Exactly eight agent_skills entries must be declared",
            )
        names: set[str] = set()
        for skill in skills:
            if not isinstance(skill, dict):
                continue
            folder = skill.get("folder")
            if not isinstance(folder, str):
                findings.add(
                    "agent",
                    agent_name,
                    "Skill folder is required",
                )
                continue
            normalized = folder.strip().strip("/")
            if not normalized.startswith("skills/"):
                findings.add(
                    "agent",
                    agent_name,
                    "Skill folder must be relative and start with skills/",
                )
                continue
            skill_name_value = PurePosixPath(normalized).name
            names.add(skill_name_value)
            target = str(PurePosixPath("agents") / normalized / "SKILL.md")
            if target not in entries:
                findings.add(
                    "skills",
                    target,
                    "Skill reference file is missing",
                )
        if names != EXPECTED_SKILLS:
            findings.add(
                "agent",
                agent_name,
                "Skill names do not match the eight required skills",
            )

    dir_prefix = "agents/skills/"
    skill_dirs = {
        PurePosixPath(name).parts[2]
        for name in entries
        if name.startswith(dir_prefix) and len(PurePosixPath(name).parts) >= 4
    }
    if skill_dirs != EXPECTED_SKILLS:
        findings.add(
            "skills",
            "agents/skills",
            "Exactly eight skill directories must exist",
        )

    for skill_name in EXPECTED_SKILLS:
        skill_path = f"agents/skills/{skill_name}/SKILL.md"
        data = entries.get(skill_path)
        if data is None:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        frontmatter_name, description = frontmatter(skill_path, text)
        if frontmatter_name != skill_name:
            findings.add(
                "skills",
                skill_path,
                "Skill frontmatter name does not match directory",
            )
        if not description:
            findings.add(
                "skills",
                skill_path,
                "Skill frontmatter description is missing",
            )

    starters = agent.get("conversation_starters")
    if not isinstance(starters, list) or not starters:
        findings.add(
            "agent",
            agent_name,
            "Practical conversation starters are missing",
        )
    else:
        if len(starters) > MAX_CONVERSATION_STARTERS:
            findings.add(
                "agent",
                agent_name,
                f"conversation_starters exceeds " f"{MAX_CONVERSATION_STARTERS} suggestions",
            )
        for index, starter in enumerate(starters, start=1):
            if not isinstance(starter, dict):
                findings.add(
                    "agent",
                    agent_name,
                    f"Conversation starter {index} must be an object",
                )
                continue
            if not isinstance(starter.get("title"), str) or not starter["title"].strip():
                findings.add(
                    "agent",
                    agent_name,
                    f"Conversation starter {index} title is missing",
                )
            if not isinstance(starter.get("text"), str) or not starter["text"].strip():
                findings.add(
                    "agent",
                    agent_name,
                    f"Conversation starter {index} text is missing",
                )

    return agent


def check_plugin_placeholder(
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    if "agents/plugins/plugin-manifest.json" not in entries:
        return
    if "agents/plugins/plugin-manifest.json" not in entries:
        return
    plugin = load_json_entry(
        entries,
        "agents/plugins/plugin-manifest.json",
    )
    if plugin is None:
        findings.add(
            "plugin",
            "agents/plugins/plugin-manifest.json",
            "Design-only plugin placeholder manifest is missing",
        )
    else:
        if plugin.get("functions") not in (None, []):
            findings.add(
                "plugin",
                "agents/plugins/plugin-manifest.json",
                "Live plugin functions are prohibited",
            )
        if plugin.get("runtimes") not in (None, []):
            findings.add(
                "plugin",
                "agents/plugins/plugin-manifest.json",
                "Live plugin runtimes are prohibited",
            )

    openapi = entries.get("agents/plugins/openapi.yaml")
    if openapi is None:
        findings.add(
            "plugin",
            "agents/plugins/openapi.yaml",
            "Design-only OpenAPI placeholder is missing",
        )
        return
    try:
        text = openapi.decode("utf-8")
    except UnicodeDecodeError:
        findings.add(
            "plugin",
            "agents/plugins/openapi.yaml",
            "OpenAPI placeholder must be UTF-8",
        )
        return
    if "paths: {}" not in text:
        findings.add(
            "plugin",
            "agents/plugins/openapi.yaml",
            "OpenAPI placeholder must define no live functions",
        )


def check_adaptive_card(
    entries: dict[str, bytes],
    findings: FindingCollector,
) -> None:
    if "agents/adaptive-cards/flow-review.card.json" not in entries:
        return
    if "agents/adaptive-cards/flow-review.card.json" not in entries:
        return
    card = load_json_entry(
        entries,
        "agents/adaptive-cards/flow-review.card.json",
    )
    if card is None:
        findings.add(
            "adaptive-card",
            "agents/adaptive-cards/flow-review.card.json",
            "Flow review adaptive card is missing or invalid",
        )
        return
    if card.get("type") != "AdaptiveCard":
        findings.add(
            "adaptive-card",
            "agents/adaptive-cards/flow-review.card.json",
            "AdaptiveCard type is missing",
        )
    if card.get("actions") not in (None, []):
        findings.add(
            "adaptive-card",
            "agents/adaptive-cards/flow-review.card.json",
            "Adaptive card must not declare live actions",
        )


def check_standalone_skill(
    findings: FindingCollector,
) -> None:
    skill_zip = PROJECT_ROOT / "dist" / "power-automate-d365-flow-expert.skill.zip"
    if not skill_zip.is_file():
        findings.add(
            "standalone-skill",
            str(skill_zip),
            "Standalone skill ZIP is missing",
        )
        return
    try:
        entries = read_safe_zip(skill_zip)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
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
        return
    skill_markdown_count = sum(1 for name in entries if PurePosixPath(name).name == "SKILL.md")
    if skill_markdown_count != 1:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            "Standalone skill ZIP must contain exactly one SKILL.md",
        )
    if skill_zip.stat().st_size > MAX_STANDALONE_SKILL_BYTES:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            f"Standalone skill ZIP exceeds {MAX_STANDALONE_SKILL_BYTES // (1024 * 1024)} MB",
        )
    if len(entries) > MAX_SKILL_FILES:
        findings.add(
            "standalone-skill",
            str(skill_zip),
            f"Standalone skill exceeds {MAX_SKILL_FILES} files",
        )
    for name, data in sorted(entries.items()):
        pure = PurePosixPath(name)
        if any(
            part
            in {
                ".git",
                ".mypy_cache",
                ".pytest_cache",
                ".ruff_cache",
                "__pycache__",
                ".venv",
                "venv",
                "node_modules",
                "build",
                "ci",
                "dist",
                "docs",
                "evals",
                "fixtures",
                "schemas",
                "templates",
                "tests",
                "tools",
            }
            for part in pure.parts
        ):
            findings.add(
                "standalone-skill",
                name,
                "Source-control, test, build, cache, or source-only entry",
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
        if pure.suffix.lower() in TEXT_SUFFIXES:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for pattern in FORBIDDEN_STANDALONE_PATTERNS:
                if pattern.search(text):
                    findings.add(
                        "standalone-skill",
                        name,
                        "Repository, credential, or private-access reference is prohibited",
                    )
                    break
            if pure.suffix.lower() in {
                ".py",
                ".js",
                ".mjs",
                ".cjs",
                ".ts",
                ".mts",
                ".sh",
                ".bash",
                ".ps1",
            }:
                for pattern in FORBIDDEN_SCRIPT_PATTERNS:
                    if pattern.search(text):
                        findings.add(
                            "standalone-skill",
                            name,
                            "Network, package-install, shell, or dynamic-dependency "
                            "behavior is prohibited",
                        )
                        break
            if name == "SKILL.md":
                if text.startswith("\ufeff"):
                    findings.add(
                        "standalone-skill",
                        name,
                        "SKILL.md must not contain a UTF-8 BOM",
                    )
                skill_name, description = frontmatter(name, text)
                if not skill_name:
                    findings.add(
                        "standalone-skill",
                        name,
                        "SKILL.md front matter name is missing",
                    )
                elif (
                    len(skill_name) > MAX_SKILL_NAME_CHARS
                    or not re.fullmatch(
                        r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?",
                        skill_name,
                    )
                    or "--" in skill_name
                ):
                    findings.add(
                        "standalone-skill",
                        name,
                        "SKILL.md name must use lowercase letters, digits, " "and single hyphens",
                    )
                if not description:
                    findings.add(
                        "standalone-skill",
                        name,
                        "SKILL.md front matter description is missing",
                    )
                elif len(description) > MAX_SKILL_DESCRIPTION_CHARS:
                    findings.add(
                        "standalone-skill",
                        name,
                        f"SKILL.md description exceeds "
                        f"{MAX_SKILL_DESCRIPTION_CHARS:,} characters",
                    )
                end = text.find("\n---\n", 4)
                body = text[end + 5 :] if end >= 0 else ""
                if len(body.strip()) >= MAX_SKILL_INSTRUCTION_CHARS:
                    findings.add(
                        "standalone-skill",
                        name,
                        f"SKILL.md instruction body must be under "
                        f"{MAX_SKILL_INSTRUCTION_CHARS:,} characters",
                    )


def check_fixture_reports(
    findings: FindingCollector,
    *,
    include_fixtures: bool,
) -> None:
    if not include_fixtures:
        return
    fixtures = PROJECT_ROOT / "fixtures"
    cases = (
        ("solution-export.zip", "solution_export"),
        ("legacy-flow-package.zip", "legacy_package"),
        ("bare-flow.json", "bare_definition"),
    )
    for filename, expected_format in cases:
        fixture = fixtures / filename
        if not fixture.is_file():
            findings.add(
                "fixture",
                str(fixture),
                "Required synthetic fixture is missing",
            )
            continue
        try:
            report = analyze_package(fixture)
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            findings.add(
                "fixture",
                filename,
                f"Fixture parser failed: {exc}",
            )
            continue
        source_format = report.get("source_format")
        if source_format != expected_format:
            findings.add(
                "fixture",
                filename,
                f"Expected source_format {expected_format}, got {source_format}",
            )
        for required_key in (
            "flow_name",
            "triggers",
            "actions",
            "connections",
            "environment_variables",
            "warnings",
            "mermaid",
        ):
            if required_key not in report:
                findings.add(
                    "fixture",
                    filename,
                    f"Report is missing required key {required_key}",
                )
        dumped = json.dumps(report)
        for forbidden in (
            "fixture-secret-value-do-not-report",
            "Synthetic Dataverse Connection",
            "Synthetic Teams Connection",
        ):
            if forbidden in dumped:
                findings.add(
                    "fixture",
                    filename,
                    f"Sensitive fixture value leaked: {forbidden}",
                )


def validate_package(
    source: str | Path,
    *,
    include_fixtures: bool = True,
) -> dict[str, Any]:
    findings = FindingCollector()
    entries = read_source_entries(Path(source), findings)
    check_json_syntax(entries, findings)
    manifest = check_app_manifest(entries, findings)
    if manifest is not None:
        check_declarative_manifest(entries, manifest, findings)
    check_skill_limits(entries, findings)
    check_plugin_placeholder(entries, findings)
    check_adaptive_card(entries, findings)
    check_standalone_skill(findings)
    check_fixture_reports(
        findings,
        include_fixtures=include_fixtures,
    )
    return {
        "ok": not findings.items,
        "findings": findings.items,
        "source": str(Path(source).resolve()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        nargs="?",
        default=str(DEFAULT_SOURCE),
        help="appPackage directory/project or deployable app ZIP",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON",
    )
    parser.add_argument(
        "--skip-fixtures",
        action="store_true",
        help="Skip synthetic parser fixture checks",
    )
    args = parser.parse_args()

    try:
        result = validate_package(
            args.source,
            include_fixtures=not args.skip_fixtures,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result = {
            "ok": False,
            "findings": [
                {
                    "category": "validator",
                    "path": str(args.source),
                    "message": str(exc),
                }
            ],
            "source": str(Path(args.source).resolve()),
        }

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        if result["ok"]:
            print("Package validation passed")
        else:
            print("Package validation found findings:")
            for finding in result["findings"]:
                print(f"- [{finding['category']}] " f"{finding['path']}: {finding['message']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
