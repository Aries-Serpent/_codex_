#!/usr/bin/env python3
"""Shared frontmatter and instruction validation for M365 Copilot skills."""

from __future__ import annotations

import ast
import re
from typing import Any

MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
MAX_SKILL_INSTRUCTION_CHARS = 20_000

SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
FRONTMATTER_PATTERN = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)


class SkillValidationError(ValueError):
    """Raised when skill frontmatter or instruction limits are invalid."""


def parse_skill_markdown(text: str) -> tuple[str, str, str]:
    """Parse name, description, and body from an agent-skills SKILL.md."""

    if not isinstance(text, str):
        raise SkillValidationError("SKILL.md must be UTF-8 text")
    if text.startswith("\ufeff"):
        raise SkillValidationError("SKILL.md must not contain a UTF-8 BOM")
    match = FRONTMATTER_PATTERN.match(text)
    if match is None:
        raise SkillValidationError("SKILL.md is missing valid YAML front matter")

    fields: dict[str, str] = {}
    seen_keys: set[str] = set()
    for line in match.group("yaml").splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        normalized_key = key.strip()
        if normalized_key in seen_keys:
            raise SkillValidationError(
                f"SKILL.md front matter contains duplicate key: {normalized_key}"
            )
        seen_keys.add(normalized_key)
        fields[normalized_key] = value.strip()

    name = fields.get("name")
    description = fields.get("description")
    if name is None or not name:
        raise SkillValidationError("SKILL.md front matter is missing name")
    if description is None or not description:
        raise SkillValidationError("SKILL.md front matter is missing description")
    if name.startswith(("'", '"')) or name.endswith(("'", '"')):
        raise SkillValidationError("SKILL.md name must be unquoted")
    if description.startswith(("'", '"')) or description.endswith(("'", '"')):
        raise SkillValidationError("SKILL.md description must be unquoted")

    body = text[match.end() :].strip()
    validate_skill_metadata(name, description)
    if len(body) >= MAX_SKILL_INSTRUCTION_CHARS:
        raise SkillValidationError(
            "SKILL.md instruction body must be under " f"{MAX_SKILL_INSTRUCTION_CHARS:,} characters"
        )
    return name, description, body


def validate_skill_metadata(name: str, description: str) -> None:
    """Validate skill name and description limits."""

    if not isinstance(name, str) or not name:
        raise SkillValidationError("SKILL.md name must be non-empty")
    if len(name) > MAX_SKILL_NAME_CHARS:
        raise SkillValidationError(f"SKILL.md name exceeds {MAX_SKILL_NAME_CHARS} characters")
    if not SKILL_NAME_PATTERN.fullmatch(name):
        raise SkillValidationError(
            "SKILL.md name must use lowercase ASCII letters, digits, " "and single hyphens"
        )
    if "--" in name:
        raise SkillValidationError("SKILL.md name must not contain consecutive hyphens")
    if not isinstance(description, str) or not description:
        raise SkillValidationError("SKILL.md description must be non-empty")
    if len(description) > MAX_SKILL_DESCRIPTION_CHARS:
        raise SkillValidationError(
            f"SKILL.md description exceeds " f"{MAX_SKILL_DESCRIPTION_CHARS:,} characters"
        )


def validate_python_script_safety(name: str, text: str) -> None:
    """Reject Python APIs that can execute processes or access networks."""

    try:
        tree = ast.parse(text, filename=name)
    except SyntaxError as exc:
        raise SkillValidationError(f"Python skill script is not valid syntax: {name}") from exc

    denied_import_roots = {
        "ctypes",
        "ftplib",
        "http",
        "httpx",
        "importlib",
        "multiprocessing",
        "os",
        "requests",
        "runpy",
        "socket",
        "smtplib",
        "subprocess",
        "telnetlib",
        "urllib",
        "urllib3",
    }
    denied_roots = {
        "builtins",
        "ctypes",
        "importlib",
        "os",
        "runpy",
        "socket",
        "subprocess",
    }

    def dotted_name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            prefix = dotted_name(node.value)
            return f"{prefix}.{node.attr}" if prefix else node.attr
        return ""

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in denied_import_roots:
                    raise SkillValidationError(
                        f"Python skill script imports prohibited "
                        f"execution/network module {alias.name}: {name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".", 1)[0]
            if root in denied_import_roots:
                raise SkillValidationError(
                    f"Python skill script imports prohibited "
                    f"execution/network module {node.module}: {name}"
                )
        elif isinstance(node, ast.Call):
            call_name = dotted_name(node.func)
            root = call_name.split(".", 1)[0]
            if isinstance(node.func, ast.Subscript):
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic subscript " f"execution: {name}"
                )
            if any(
                marker in call_name
                for marker in (
                    "__builtins__",
                    "globals",
                    "locals",
                    "vars",
                    "getattr",
                    "setattr",
                    "delattr",
                    "breakpoint",
                )
            ):
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic execution " f"{call_name}: {name}"
                )
            if call_name in {
                "eval",
                "exec",
                "__import__",
                "compile",
                "builtins.eval",
                "builtins.exec",
                "builtins.compile",
            }:
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic execution " f"{call_name}: {name}"
                )
            if root in denied_roots:
                raise SkillValidationError(
                    f"Python skill script uses prohibited execution/network "
                    f"API {call_name}: {name}"
                )


def parse_frontmatter(text: str) -> tuple[str | None, str | None]:
    """Best-effort parser used by legacy app-package validators."""

    if not isinstance(text, str) or not text.startswith("---\n"):
        return None, None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, None
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()
    name = fields.get("name")
    description = fields.get("description")
    return name, description
