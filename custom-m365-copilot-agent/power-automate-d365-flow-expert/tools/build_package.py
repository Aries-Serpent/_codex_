#!/usr/bin/env python3
"""Build the app package and standalone ZIP-solution-inspector skill."""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROOT = PROJECT_ROOT.parent
CATALOG_TOOLS = CATALOG_ROOT / "tools"
if str(CATALOG_TOOLS) not in sys.path:
    sys.path.insert(0, str(CATALOG_TOOLS))
from skill_validation import (  # type: ignore[no-redef]  # noqa: E402
    SkillValidationError,
    parse_skill_markdown,
    validate_python_script_safety,
)

DEFAULT_SOURCE = PROJECT_ROOT / "appPackage"
DEFAULT_OUTPUT = DEFAULT_SOURCE / "build" / "power-automate-d365-flow-expert.zip"
DEFAULT_SKILL_OUTPUT = PROJECT_ROOT / "dist" / "power-automate-d365-flow-expert.skill.zip"

MACRO_PATTERN = re.compile(
    r"\$\[file\(\s*['\"]([^'\"]+)['\"]\s*\)\]",
)
MAX_APP_PACKAGE_BYTES = 10 * 1024 * 1024
MAX_STANDALONE_SKILL_BYTES = 50 * 1024 * 1024
MAX_SKILL_FILE_BYTES = 25 * 1024 * 1024
MAX_SKILL_FILES = 350
MAX_SKILL_FILE_DEPTH = 3
MAX_SKILL_INSTRUCTION_CHARS = 20_000
MAX_SKILL_TOTAL_BYTES = 128 * 1024 * 1024
MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
SKILL_FRONTMATTER_PATTERN = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)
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
    "fixtures",
    "node_modules",
    "schemas",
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
    if not path.is_dir():
        raise BuildError(f"App-package source directory not found: {path}")
    if not (path / "manifest.json").is_file():
        candidate = path / "appPackage"
        if (candidate / "manifest.json").is_file():
            path = candidate.resolve()
        else:
            raise BuildError(f"No appPackage manifest.json found under: {path}")
    return path


def inline_instruction_macros(text: str, base: Path) -> str:
    def replace(match: re.Match[str]) -> str:
        raw = match.group(1).replace("\\", "/")
        target = base / raw
        target = target.resolve()
        try:
            target.relative_to(base.resolve())
        except ValueError as exc:
            raise BuildError(f"Instruction macro resolves outside agent directory: {raw}") from exc
        if not target.is_file():
            raise BuildError(f"Instruction macro target not found: {raw}")
        return target.read_text(encoding="utf-8").strip()

    return MACRO_PATTERN.sub(replace, text)


def inline_macros_in_json(path: Path) -> bytes:
    value = json.loads(path.read_text(encoding="utf-8"))

    def visit(item: object) -> object:
        if isinstance(item, dict):
            return {str(key): visit(child) for key, child in item.items()}
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, str):
            return inline_instruction_macros(item, path.parent)
        return item

    rendered = visit(value)
    return (json.dumps(rendered, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_deterministic_zip(
    output: Path,
    staged: Iterable[tuple[str, bytes]],
) -> dict[str, object]:
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = list(staged)
    names = [name for name, _ in entries]
    if len(names) != len(set(names)):
        raise BuildError("Duplicate archive entries detected")

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100644 & 0xFFFF) << 16
            archive.writestr(info, data)

    return {
        "output": str(output),
        "entries": len(entries),
        "size": output.stat().st_size,
    }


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
    suffix = PurePosixPath(name).suffix.lower()
    if suffix == ".py":
        try:
            validate_python_script_safety(name, text)
        except SkillValidationError as exc:
            raise BuildError(str(exc)) from exc
        return
    for pattern in FORBIDDEN_SCRIPT_PATTERNS:
        if pattern.search(text):
            raise BuildError(
                f"Skill script contains prohibited network, package, shell, "
                f"or dynamic-dependency behavior: {name}"
            )


def build_app_package(
    source: str | Path,
    output: str | Path,
) -> dict[str, Any]:
    source_dir = resolve_source(source)
    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()

    if not (source_dir / "manifest.json").is_file():
        raise BuildError("manifest.json must be at the package root")

    staged: list[tuple[str, bytes]] = []
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise BuildError(
                f"Symlinks are prohibited in app package: "
                f"{path.relative_to(source_dir).as_posix()}"
            )
        relative = path.relative_to(source_dir)
        if any(part in SOURCE_ONLY_DIRS for part in relative.parts):
            continue
        if relative.suffix.lower() in SOURCE_ONLY_SUFFIXES:
            continue
        if path.resolve() == output_path:
            continue

        if relative.suffix.lower() == ".json":
            try:
                data = inline_macros_in_json(path)
            except json.JSONDecodeError as exc:
                raise BuildError(
                    f"Invalid JSON in source file " f"{relative.as_posix()}: {exc}"
                ) from exc
        else:
            data = path.read_bytes()
        check_script_safety(relative.as_posix(), data)
        staged.append((relative.as_posix(), data))

    names = [name for name, _ in staged]
    if "manifest.json" not in names:
        raise BuildError("manifest.json must be at the ZIP root")

    result = write_deterministic_zip(output_path, staged)
    if output_path.stat().st_size > MAX_APP_PACKAGE_BYTES:
        raise BuildError(f"App package exceeds " f"{MAX_APP_PACKAGE_BYTES // (1024 * 1024)} MB")
    result["source"] = str(source_dir)
    return result


def build_standalone_skill(
    skill_source: str | Path,
    output: str | Path,
) -> dict[str, Any]:
    skill_dir = Path(skill_source).expanduser()
    if not skill_dir.is_absolute():
        skill_dir = Path.cwd() / skill_dir
    skill_dir = skill_dir.resolve()
    if not skill_dir.is_dir():
        raise BuildError(f"Standalone skill source not found: {skill_dir}")
    skill_markdown = skill_dir / "SKILL.md"
    if not skill_markdown.is_file():
        raise BuildError(f"Standalone skill is missing SKILL.md: {skill_dir}")

    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()

    staged: list[tuple[str, bytes]] = []
    total_decompressed_size = 0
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
        total_decompressed_size += len(data)
        if total_decompressed_size > MAX_SKILL_TOTAL_BYTES:
            raise BuildError(
                f"Standalone skill decompressed size exceeds "
                f"{MAX_SKILL_TOTAL_BYTES // (1024 * 1024)} MB"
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
    skill_markdown_count = sum(1 for name in names if name.rsplit("/", 1)[-1] == "SKILL.md")
    if names.count("SKILL.md") != 1 or skill_markdown_count != 1:
        raise BuildError("Standalone skill ZIP must contain exactly one root SKILL.md")
    skill_text = dict(staged).get("SKILL.md")
    if skill_text is not None:
        try:
            text = skill_text.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BuildError("SKILL.md must be UTF-8") from exc
        try:
            parse_skill_markdown(text)
        except SkillValidationError as exc:
            raise BuildError(str(exc)) from exc
    result = write_deterministic_zip(output_path, staged)
    if output_path.stat().st_size > MAX_STANDALONE_SKILL_BYTES:
        raise BuildError(
            f"Standalone skill ZIP exceeds " f"{MAX_STANDALONE_SKILL_BYTES // (1024 * 1024)} MB"
        )
    return result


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
        help="Deployable app-package ZIP",
    )
    parser.add_argument(
        "--skill-output",
        default=str(DEFAULT_SKILL_OUTPUT),
        help="Standalone zip-solution-inspector skill ZIP",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        app_result = build_app_package(args.source, args.output)
        skill_source = resolve_source(args.source) / "agents" / "skills" / "zip-solution-inspector"
        skill_result = build_standalone_skill(
            skill_source,
            args.skill_output,
        )
    except (
        BuildError,
        OSError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
    ) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    result = {
        "ok": True,
        "app": app_result,
        "standalone_skill": skill_result,
    }
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(f"Built {app_result['output']} " f"({app_result['entries']} entries)")
        print(f"Built {skill_result['output']} " f"({skill_result['entries']} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
