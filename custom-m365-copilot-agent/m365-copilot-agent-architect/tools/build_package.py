#!/usr/bin/env python3
"""Build a root-relative M365 Copilot app package ZIP."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Iterable, Mapping

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = PROJECT_ROOT / "appPackage"
DEFAULT_OUTPUT = DEFAULT_SOURCE / "build" / "m365-copilot-agent-architect.zip"
DEFAULT_SKILL_OUTPUT = PROJECT_ROOT / "dist" / "manifest-author.skill.zip"

SOURCE_ONLY_DIRS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "ci",
    "dist",
    "docs",
    "evals",
    "node_modules",
    "schemas",
    "templates",
    "tests",
    "tools",
    "venv",
}
SOURCE_ONLY_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".tmp",
    ".log",
    ".bak",
    ".swp",
)
SOURCE_ONLY_FILES = {
    ".DS_Store",
    "Thumbs.db",
    ".gitignore",
    ".gitattributes",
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
}
MACRO_PATTERN = re.compile(r"\$\{\{\s*([^{}]+?)\s*\}\}|\{\{\s*([^{}]+?)\s*\}\}")
MAX_APP_PACKAGE_BYTES = 10 * 1024 * 1024
MAX_STANDALONE_SKILL_BYTES = 50 * 1024 * 1024
MAX_SKILL_FILE_BYTES = 25 * 1024 * 1024
MAX_SKILL_FILES = 350
MAX_SKILL_FILE_DEPTH = 3
MAX_SKILL_INSTRUCTION_CHARS = 20_000
MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
SKILL_FRONTMATTER_PATTERN = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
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


class BuildError(RuntimeError):
    """Raised for unsafe or incomplete package builds."""


def resolve_source(source: str | Path) -> Path:
    path = Path(source).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    if path.is_file():
        raise BuildError(f"Source must be a directory: {path}")
    if not path.is_dir():
        raise BuildError(f"Source directory not found: {path}")
    if (path / "manifest.json").is_file():
        return path
    candidate = path / "appPackage"
    if (candidate / "manifest.json").is_file():
        return candidate.resolve()
    raise BuildError(f"No manifest.json found under source: {path}")


def parse_macros(items: Iterable[str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise BuildError(f"Macro must use NAME=VALUE: {item}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise BuildError("Macro name cannot be empty")
        result[key] = value
        result[key.lower()] = value
    for key, value in os.environ.items():
        result[f"env.{key}"] = value
        result[key] = value
        result[key.lower()] = value
    return result


def substitute_macros(
    text: str,
    macros: Mapping[str, str],
    *,
    strict: bool = True,
) -> str:
    unresolved: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = (match.group(1) or match.group(2)).strip()
        candidates = (
            key,
            key.lower(),
            key.replace("config.", "", 1) if key.startswith("config.") else key,
            key.replace("env.", "", 1) if key.startswith("env.") else key,
        )
        for candidate in candidates:
            if candidate in macros:
                return macros[candidate]
        unresolved.append(key)
        return match.group(0)

    rendered = MACRO_PATTERN.sub(replace, text)
    if unresolved and strict:
        names = ", ".join(sorted(set(unresolved)))
        raise BuildError(f"Unresolved Toolkit macros: {names}")
    return rendered


def is_excluded(relative: Path, extra_excludes: Iterable[str] = ()) -> bool:
    posix = relative.as_posix()
    if relative.parts and relative.parts[0] in SOURCE_ONLY_DIRS:
        return True
    if relative.parts[:2] != ("agents", "skills"):
        if any(part in SOURCE_ONLY_DIRS for part in relative.parts):
            return True
    if relative.name in SOURCE_ONLY_FILES:
        return True
    if relative.suffix.lower() in SOURCE_ONLY_SUFFIXES:
        return True
    for item in extra_excludes:
        pattern = item.strip().replace("\\", "/").strip("/")
        if not pattern:
            continue
        if posix == pattern or posix.startswith(pattern + "/"):
            return True
        if relative.name == pattern:
            return True
    return False


def check_script_safety(name: str, data: bytes) -> None:
    if not data:
        return
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return
    if not name.lower().endswith(
        (".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".sh", ".bash", ".ps1")
    ):
        return
    for pattern in FORBIDDEN_SCRIPT_PATTERNS:
        if pattern.search(text):
            raise BuildError(
                f"Skill script contains prohibited network, package, shell, "
                f"or dynamic-dependency behavior: {name}"
            )


def build_package(
    source: str | Path,
    output: str | Path,
    *,
    macros: Mapping[str, str] | None = None,
    excludes: Iterable[str] = (),
    strict_macros: bool = True,
) -> dict[str, object]:
    source_dir = resolve_source(source)
    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if not (source_dir / "manifest.json").is_file():
        raise BuildError(f"Root manifest missing: {source_dir / 'manifest.json'}")

    macro_map = dict(macros or {})
    extra_excludes = tuple(excludes)
    staged: list[tuple[str, bytes, bool]] = []
    secret_sources: list[tuple[str, bytes]] = []

    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise BuildError(
                f"Symlinks are prohibited in app package: "
                f"{path.relative_to(source_dir).as_posix()}"
            )
        relative = path.relative_to(source_dir)
        if is_excluded(relative, extra_excludes):
            continue
        resolved_output = output_path.resolve()
        if path.resolve() == resolved_output:
            continue

        data = path.read_bytes()
        if relative.suffix.lower() in TEXT_SUFFIXES:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                staged.append((relative.as_posix(), data, False))
            else:
                rendered = substitute_macros(
                    text,
                    macro_map,
                    strict=strict_macros,
                )
                rendered_data = rendered.encode("utf-8")
                staged.append((relative.as_posix(), rendered_data, True))
                secret_sources.append((relative.as_posix(), rendered_data))
        else:
            staged.append((relative.as_posix(), data, False))
        check_script_safety(relative.as_posix(), data)

    names = [name for name, _, _ in staged]
    if len(names) != len(set(names)):
        raise BuildError("Duplicate archive entries detected")
    if "manifest.json" not in names:
        raise BuildError("manifest.json must be at the archive root")

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name, data, _text in staged:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100644 & 0xFFFF) << 16
            archive.writestr(info, data)

    if output_path.stat().st_size > MAX_APP_PACKAGE_BYTES:
        raise BuildError(f"App package exceeds " f"{MAX_APP_PACKAGE_BYTES // (1024 * 1024)} MB")

    return {
        "source": str(source_dir),
        "output": str(output_path),
        "entries": len(staged),
        "size": output_path.stat().st_size,
    }


def build_standalone_skill(
    skill_source: str | Path,
    output: str | Path,
) -> dict[str, object]:
    skill_dir = Path(skill_source).expanduser()
    if not skill_dir.is_absolute():
        skill_dir = Path.cwd() / skill_dir
    skill_dir = skill_dir.resolve()
    if not skill_dir.is_dir():
        raise BuildError(f"Standalone skill source not found: {skill_dir}")
    if not (skill_dir / "SKILL.md").is_file():
        raise BuildError(f"Standalone skill is missing SKILL.md: {skill_dir}")

    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    staged: list[tuple[str, bytes]] = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise BuildError(
                f"Symlinks are prohibited in standalone skill: "
                f"{path.relative_to(skill_dir).as_posix()}"
            )
        relative = path.relative_to(skill_dir)
        if any(part in SOURCE_ONLY_DIRS for part in relative.parts):
            continue
        if relative.suffix.lower() in SOURCE_ONLY_SUFFIXES:
            continue
        data = path.read_bytes()
        if len(data) > MAX_SKILL_FILE_BYTES:
            raise BuildError(
                f"Standalone skill file exceeds "
                f"{MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB: "
                f"{relative.as_posix()}"
            )
        if len(relative.parts) > 1 + MAX_SKILL_FILE_DEPTH:
            raise BuildError(
                f"Standalone skill exceeds "
                f"{MAX_SKILL_FILE_DEPTH}-level supporting-file depth: "
                f"{relative.as_posix()}"
            )
        check_script_safety(relative.as_posix(), data)
        staged.append((relative.as_posix(), data))

    names = [name for name, _ in staged]
    if len(names) > MAX_SKILL_FILES:
        raise BuildError(f"Standalone skill exceeds {MAX_SKILL_FILES} files")
    if len(names) != len(set(names)):
        raise BuildError("Duplicate archive entries detected")
    skill_markdown_count = sum(1 for name in names if name.rsplit("/", 1)[-1] == "SKILL.md")
    if names.count("SKILL.md") != 1 or skill_markdown_count != 1:
        raise BuildError("Standalone skill ZIP must contain exactly one root SKILL.md")
    skill_text = dict(staged).get("SKILL.md")
    if skill_text is not None:
        try:
            text = skill_text.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BuildError("SKILL.md must be UTF-8") from exc
        if text.startswith("\ufeff"):
            raise BuildError("SKILL.md must not contain a UTF-8 BOM")
        match = SKILL_FRONTMATTER_PATTERN.match(text)
        if match is None:
            raise BuildError("SKILL.md is missing valid YAML front matter")
        fields: dict[str, str] = {}
        for line in match.group("yaml").splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
        skill_name = fields.get("name")
        description = fields.get("description")
        if not skill_name or skill_name.startswith(("'", '"')) or skill_name.endswith(("'", '"')):
            raise BuildError("SKILL.md name is missing or quoted")
        if (
            not description
            or description.startswith(("'", '"'))
            or description.endswith(("'", '"'))
        ):
            raise BuildError("SKILL.md description is missing or quoted")
        if len(skill_name) > MAX_SKILL_NAME_CHARS:
            raise BuildError(f"SKILL.md name exceeds {MAX_SKILL_NAME_CHARS} characters")
        if not SKILL_NAME_PATTERN.fullmatch(skill_name) or "--" in skill_name:
            raise BuildError("SKILL.md name is not valid lowercase hyphenated slug")
        if len(description) > MAX_SKILL_DESCRIPTION_CHARS:
            raise BuildError(
                f"SKILL.md description exceeds " f"{MAX_SKILL_DESCRIPTION_CHARS:,} characters"
            )
        body = text[match.end() :].strip()
        if len(body) >= MAX_SKILL_INSTRUCTION_CHARS:
            raise BuildError(
                f"SKILL.md instruction body must be under "
                f"{MAX_SKILL_INSTRUCTION_CHARS:,} characters"
            )

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name, data in staged:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100644 & 0xFFFF) << 16
            archive.writestr(info, data)

    if output_path.stat().st_size > MAX_STANDALONE_SKILL_BYTES:
        raise BuildError(
            f"Standalone skill ZIP exceeds " f"{MAX_STANDALONE_SKILL_BYTES // (1024 * 1024)} MB"
        )
    return {
        "output": str(output_path),
        "entries": len(staged),
        "size": output_path.stat().st_size,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        "-s",
        default=str(DEFAULT_SOURCE),
        help="appPackage directory or project root",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=str(DEFAULT_OUTPUT),
        help="Destination ZIP",
    )
    parser.add_argument(
        "--macro",
        "--set",
        dest="macros",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="Inline a Toolkit macro (repeatable)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATH",
        help="Additional source-relative exclusion (repeatable)",
    )
    parser.add_argument(
        "--allow-unresolved-macros",
        action="store_true",
        help="Keep unresolved Toolkit macros instead of failing",
    )
    parser.add_argument(
        "--skill-output",
        default=str(DEFAULT_SKILL_OUTPUT),
        help="Standalone manifest-author skill ZIP",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args()

    try:
        macro_map = parse_macros(args.macros)
        result = build_package(
            args.source,
            args.output,
            macros=macro_map,
            excludes=args.exclude,
            strict_macros=not args.allow_unresolved_macros,
        )
        skill_source = resolve_source(args.source) / "agents" / "skills" / "manifest-author"
        skill_result = build_standalone_skill(
            skill_source,
            args.skill_output,
        )
    except (BuildError, OSError, zipfile.BadZipFile) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(
            json.dumps(
                {"ok": True, "app": result, "standalone_skill": skill_result},
                sort_keys=True,
            )
        )
    else:
        print(f"Built {result['output']} " f"({result['entries']} entries, {result['size']} bytes)")
        print(
            f"Built {skill_result['output']} "
            f"({skill_result['entries']} entries, {skill_result['size']} bytes)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
