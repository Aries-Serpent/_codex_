#!/usr/bin/env python3
"""Build deterministic, uploadable Microsoft 365 Copilot skill ZIP packages."""

from __future__ import annotations

import argparse
import json
import re
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable, cast

CATALOG_ROOT = Path(__file__).resolve().parents[1]
CATALOG_TOOLS = CATALOG_ROOT / "tools"
if str(CATALOG_TOOLS) not in sys.path:
    sys.path.insert(0, str(CATALOG_TOOLS))
from skill_validation import (
    SkillValidationError,
)
from skill_validation import parse_skill_markdown as parse_skill_markdown_shared  # type: ignore[no-redef]  # noqa: E402
from skill_validation import validate_python_script_safety
from skill_validation import validate_skill_metadata as validate_skill_metadata_shared

DEFAULT_SOURCE_ROOT = CATALOG_ROOT / "skills"
DEFAULT_OUTPUT_ROOT = CATALOG_ROOT / "dist" / "skills"

MAX_SKILL_ZIP_BYTES = 50 * 1024 * 1024
MAX_SKILL_FILE_BYTES = 25 * 1024 * 1024
MAX_SKILL_FILES = 350
MAX_SKILL_DEPTH = 3
MAX_SKILL_INSTRUCTION_CHARS = 20_000
MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
MAX_SKILL_TOTAL_BYTES = 128 * 1024 * 1024

SKILL_NAME_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$",
)
FRONTMATTER_PATTERN = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)

SUPPORTED_SUFFIXES = {
    ".md",
    ".txt",
    ".utf8",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".config",
    ".csv",
    ".tsv",
    ".pdf",
    ".docx",
    ".doc",
    ".docm",
    ".xlsx",
    ".xls",
    ".xlsm",
    ".pptx",
    ".ppt",
    ".ppsm",
    ".rtf",
    ".html",
    ".htm",
    ".log",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".mts",
    ".sh",
    ".bash",
}
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".utf8",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".config",
    ".csv",
    ".tsv",
    ".html",
    ".htm",
    ".log",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".mts",
    ".sh",
    ".bash",
}

SOURCE_ONLY_DIRS = {
    ".git",
    "ci",
    "docs",
    "evals",
    "fixtures",
    "schemas",
    "templates",
    "tests",
    "tools",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
SOURCE_ONLY_FILES = {
    ".DS_Store",
    "Thumbs.db",
    ".gitignore",
    ".gitattributes",
}
SOURCE_ONLY_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
    ".log",
    ".bak",
    ".swp",
}

FORBIDDEN_TEXT_PATTERNS = (
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bASIA[0-9A-Z]{16}\b"),
    re.compile(
        r"\b(?:arn:aws[a-z-]*:|s3://|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(
        r"\b[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\." r"[A-Za-z0-9_-]{20,}\b",
    ),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE),
    re.compile(
        r"\b(?:api[_ -]?key|apikey)\b.{0,24}\s*[:=]\s*" r"[\"']?[A-Za-z0-9_./+=-]{12,}",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bbearer[_ -]?token\b.{0,24}\s*[:=]\s*[A-Za-z0-9._~+/=-]{12,}",
        re.IGNORECASE,
    ),
    re.compile(
        r"\"(?:mcp|mcp_servers|mcpServers|servers|api_plugins|apiPlugins|"
        r"live_actions|runtimes)\"\s*:\s*(?!null|(?:\[\s*\])|(?:\{\s*\}))",
        re.IGNORECASE,
    ),
)

FORBIDDEN_SCRIPT_PATTERNS = (
    re.compile(r"\b(?:urllib|urllib3|requests|http\.client|socket)\b", re.IGNORECASE),
    re.compile(r"\b(?:subprocess|os\.system|os\.popen)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:pip|pypi)\b.{0,30}\b(?:install|download)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:npm|pnpm|yarn)\b.{0,30}\b(?:install|add|fetch)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:curl|wget|Invoke-WebRequest)\b", re.IGNORECASE),
    re.compile(r"\b(?:fetch|XMLHttpRequest)\b\s*\(", re.IGNORECASE),
    re.compile(r"\b(?:exec|eval)\s*\(", re.IGNORECASE),
    re.compile(r"\b(?:child_process|importlib)\b", re.IGNORECASE),
)


class SkillBuildError(ValueError):
    """Raised when a skill package is unsafe or invalid."""


def _safe_relative_name(name: str) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise SkillBuildError(f"Unsafe skill entry name: {name!r}")
    posix = PurePosixPath(name)
    if name.startswith("/") or posix.is_absolute() or ".." in posix.parts:
        raise SkillBuildError(f"Unsafe or absolute skill entry: {name}")
    if posix.as_posix() != name.rstrip("/"):
        raise SkillBuildError(f"Non-canonical skill entry: {name}")
    return posix


def parse_skill_markdown(text: str) -> tuple[str, str, str]:
    try:
        return parse_skill_markdown_shared(text)
    except SkillValidationError as exc:
        raise SkillBuildError(str(exc)) from exc


def validate_skill_metadata(name: str, description: str) -> None:
    try:
        validate_skill_metadata_shared(name, description)
    except SkillValidationError as exc:
        raise SkillBuildError(str(exc)) from exc


def check_text_safety(name: str, data: bytes) -> None:
    if PurePosixPath(name).suffix.lower() not in TEXT_SUFFIXES:
        return
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillBuildError(f"Skill file must be UTF-8: {name}") from exc
    for pattern in FORBIDDEN_TEXT_PATTERNS:
        if pattern.search(text):
            raise SkillBuildError(
                f"Skill file contains prohibited source-control, "
                f"credential, or private-access content: {name}"
            )


def check_script_safety(name: str, data: bytes) -> None:
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in {
        ".py",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".mts",
        ".sh",
        ".bash",
    }:
        return
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillBuildError(f"Skill script must be UTF-8: {name}") from exc

    if suffix == ".py":
        try:
            validate_python_script_safety(name, text)
        except SkillValidationError as exc:
            raise SkillBuildError(str(exc)) from exc
        return

    for pattern in FORBIDDEN_SCRIPT_PATTERNS:
        if pattern.search(text):
            raise SkillBuildError(
                f"Skill script contains prohibited network, package, "
                f"shell, or dynamic-dependency behavior: {name}"
            )


def validate_skill_source(source: str | Path) -> dict[str, object]:
    source_dir = Path(source).expanduser()
    if not source_dir.is_absolute():
        source_dir = Path.cwd() / source_dir
    source_dir = source_dir.resolve()
    if not source_dir.is_dir():
        raise SkillBuildError(f"Skill source directory not found: {source_dir}")

    staged: dict[str, bytes] = {}
    skill_markdown_count = 0
    total_source_size = 0
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise SkillBuildError(
                f"Symlinks are prohibited in skill packages: "
                f"{path.relative_to(source_dir).as_posix()}"
            )
        relative = path.relative_to(source_dir)
        pure = PurePosixPath(relative.as_posix())
        if relative.name in SOURCE_ONLY_FILES:
            raise SkillBuildError(
                f"Source-control or OS metadata file is prohibited: " f"{pure.as_posix()}"
            )
        if relative.suffix.lower() in SOURCE_ONLY_SUFFIXES:
            raise SkillBuildError(f"Temporary or cache file is prohibited: {pure.as_posix()}")
        if any(part in SOURCE_ONLY_DIRS for part in pure.parts):
            raise SkillBuildError(
                f"Source-control, build, cache, or source-only directory "
                f"is prohibited: {pure.as_posix()}"
            )
        if relative.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise SkillBuildError(f"Unsupported skill file type: {pure.as_posix()}")
        if len(relative.parts) - 1 > MAX_SKILL_DEPTH:
            raise SkillBuildError(
                f"Skill file exceeds {MAX_SKILL_DEPTH}-level depth: " f"{pure.as_posix()}"
            )
        data = path.read_bytes()
        if len(data) > MAX_SKILL_FILE_BYTES:
            raise SkillBuildError(
                f"Skill file exceeds "
                f"{MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB: "
                f"{pure.as_posix()}"
            )
        total_source_size += len(data)
        if total_source_size > MAX_SKILL_TOTAL_BYTES:
            raise SkillBuildError(
                f"Skill source decompressed size exceeds "
                f"{MAX_SKILL_TOTAL_BYTES // (1024 * 1024)} MB"
            )
        if relative.name == "SKILL.md":
            skill_markdown_count += 1
        check_text_safety(pure.as_posix(), data)
        check_script_safety(pure.as_posix(), data)
        staged[pure.as_posix()] = data

    if skill_markdown_count != 1:
        raise SkillBuildError(
            f"Skill package must contain exactly one SKILL.md, found " f"{skill_markdown_count}"
        )
    if "SKILL.md" not in staged:
        raise SkillBuildError("SKILL.md must be at the archive root")
    if len(staged) > MAX_SKILL_FILES:
        raise SkillBuildError(f"Skill package exceeds {MAX_SKILL_FILES} files")

    try:
        skill_text = staged["SKILL.md"].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillBuildError("SKILL.md must be UTF-8") from exc
    name, description, _body = parse_skill_markdown(skill_text)
    validate_skill_metadata(name, description)

    return {
        "source": str(source_dir),
        "name": name,
        "description": description,
        "files": len(staged),
        "size": sum(len(data) for data in staged.values()),
        "staged": staged,
    }


def write_deterministic_skill_zip(
    output: str | Path,
    staged: dict[str, bytes],
) -> dict[str, object]:
    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    names = sorted(staged)
    if len(names) != len(set(names)):
        raise SkillBuildError("Duplicate skill ZIP entries detected")
    if names.count("SKILL.md") != 1:
        raise SkillBuildError("Skill ZIP must contain root SKILL.md exactly once")

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name in names:
            _safe_relative_name(name)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o100644) << 16
            archive.writestr(info, staged[name])

    if output_path.stat().st_size > MAX_SKILL_ZIP_BYTES:
        raise SkillBuildError(f"Skill ZIP exceeds " f"{MAX_SKILL_ZIP_BYTES // (1024 * 1024)} MB")
    return {
        "output": str(output_path),
        "entries": len(names),
        "size": output_path.stat().st_size,
    }


def build_skill_package(
    source: str | Path,
    output: str | Path,
) -> dict[str, object]:
    validation = validate_skill_source(source)
    staged = validation["staged"]
    if not isinstance(staged, dict):
        raise SkillBuildError("Validated skill staging payload is invalid")
    result = write_deterministic_skill_zip(output, staged)
    result["source"] = validation["source"]
    result["name"] = validation["name"]
    result["description"] = validation["description"]
    return result


def read_safe_skill_zip(path: str | Path) -> dict[str, bytes]:
    zip_path = Path(path).expanduser()
    if not zip_path.is_absolute():
        zip_path = Path.cwd() / zip_path
    zip_path = zip_path.resolve()
    if not zip_path.is_file():
        raise SkillBuildError(f"Skill ZIP not found: {zip_path}")
    if zip_path.stat().st_size > MAX_SKILL_ZIP_BYTES:
        raise SkillBuildError(f"Skill ZIP exceeds " f"{MAX_SKILL_ZIP_BYTES // (1024 * 1024)} MB")

    entries: dict[str, bytes] = {}
    names: set[str] = set()
    decompressed_size = 0
    actual_decompressed_size = 0
    with zipfile.ZipFile(zip_path, "r") as archive:
        infos = archive.infolist()
        if len(infos) > MAX_SKILL_FILES:
            raise SkillBuildError(f"Skill ZIP exceeds {MAX_SKILL_FILES} entries")
        for info in infos:
            name = info.filename
            if info.is_dir():
                raise SkillBuildError(f"Directory entries are prohibited in skill ZIP: {name}")
            pure = _safe_relative_name(name)
            normalized = pure.as_posix()
            if normalized in names:
                raise SkillBuildError(f"Duplicate skill ZIP entry: {normalized}")
            names.add(normalized)
            if info.flag_bits & 0x1:
                raise SkillBuildError(f"Encrypted skill ZIP entries are prohibited: {name}")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise SkillBuildError(f"Symbolic-link skill ZIP entries are prohibited: {name}")
            if mode and stat.S_ISCHR(mode):
                raise SkillBuildError(f"Character-device skill ZIP entries are prohibited: {name}")
            if mode and stat.S_ISBLK(mode):
                raise SkillBuildError(f"Block-device skill ZIP entries are prohibited: {name}")
            if mode and stat.S_ISFIFO(mode):
                raise SkillBuildError(f"FIFO skill ZIP entries are prohibited: {name}")
            if len(pure.parts) - 1 > MAX_SKILL_DEPTH:
                raise SkillBuildError(
                    f"Skill ZIP file exceeds " f"{MAX_SKILL_DEPTH}-level depth: {normalized}"
                )
            if (
                normalized in {".gitignore", ".gitattributes", "Thumbs.db", ".DS_Store"}
                or any(part in SOURCE_ONLY_DIRS for part in pure.parts)
                or pure.suffix.lower() in SOURCE_ONLY_SUFFIXES
            ):
                raise SkillBuildError(f"Source-only or metadata entry is prohibited: {normalized}")
            if pure.suffix.lower() not in SUPPORTED_SUFFIXES:
                raise SkillBuildError(f"Unsupported skill ZIP file type: {normalized}")
            if info.file_size > MAX_SKILL_FILE_BYTES:
                raise SkillBuildError(
                    f"Skill ZIP file exceeds "
                    f"{MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB: "
                    f"{normalized}"
                )
            decompressed_size += info.file_size
            if decompressed_size > MAX_SKILL_TOTAL_BYTES:
                raise SkillBuildError(
                    f"Skill ZIP decompressed size exceeds "
                    f"{MAX_SKILL_TOTAL_BYTES // (1024 * 1024)} MB"
                )
            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise SkillBuildError(f"Cannot safely read skill ZIP entry {name}: {exc}") from exc
            if len(data) > MAX_SKILL_FILE_BYTES:
                raise SkillBuildError(
                    f"Skill ZIP file exceeds "
                    f"{MAX_SKILL_FILE_BYTES // (1024 * 1024)} MB: "
                    f"{normalized}"
                )
            actual_decompressed_size += len(data)
            if actual_decompressed_size > MAX_SKILL_TOTAL_BYTES:
                raise SkillBuildError(
                    f"Skill ZIP decompressed size exceeds "
                    f"{MAX_SKILL_TOTAL_BYTES // (1024 * 1024)} MB"
                )
            check_text_safety(normalized, data)
            check_script_safety(normalized, data)
            entries[normalized] = data
        try:
            bad_member = archive.testzip()
        except zipfile.BadZipFile as exc:
            raise SkillBuildError(f"Bad skill ZIP: {exc}") from exc
        if bad_member:
            raise SkillBuildError(f"Skill ZIP CRC check failed for entry: {bad_member}")
    return entries


def validate_skill_zip(path: str | Path) -> dict[str, object]:
    zip_path = Path(path).expanduser()
    if not zip_path.is_absolute():
        zip_path = Path.cwd() / zip_path
    zip_path = zip_path.resolve()
    entries = read_safe_skill_zip(zip_path)

    skill_markdown_count = sum(1 for name in entries if PurePosixPath(name).name == "SKILL.md")
    if skill_markdown_count != 1:
        raise SkillBuildError(
            f"Skill package must contain exactly one SKILL.md, found " f"{skill_markdown_count}"
        )
    if "SKILL.md" not in entries:
        raise SkillBuildError("SKILL.md must be at the archive root")
    try:
        skill_text = entries["SKILL.md"].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillBuildError("SKILL.md must be UTF-8") from exc
    name, description, _body = parse_skill_markdown(skill_text)
    validate_skill_metadata(name, description)

    return {
        "ok": True,
        "output": str(zip_path),
        "name": name,
        "description": description,
        "files": len(entries),
        "size": zip_path.stat().st_size,
    }


def discover_skill_sources(source_root: str | Path) -> list[Path]:
    root = Path(source_root).expanduser()
    if not root.is_absolute():
        root = Path.cwd() / root
    root = root.resolve()
    if not root.is_dir():
        raise SkillBuildError(f"Skill source root not found: {root}")
    sources = [
        path for path in sorted(root.iterdir()) if path.is_dir() and (path / "SKILL.md").is_file()
    ]
    if not sources:
        raise SkillBuildError(f"No skill sources found under: {root}")
    return sources


def build_all_skill_packages(
    source_root: str | Path = DEFAULT_SOURCE_ROOT,
    output_root: str | Path = DEFAULT_OUTPUT_ROOT,
) -> dict[str, object]:
    sources = discover_skill_sources(source_root)
    output_directory = Path(output_root).expanduser()
    if not output_directory.is_absolute():
        output_directory = Path.cwd() / output_directory
    output_directory = output_directory.resolve()
    output_directory.mkdir(parents=True, exist_ok=True)

    validated: list[tuple[dict[str, object], Path]] = []
    validated_names: set[str] = set()
    for source in sources:
        validation = validate_skill_source(source)
        name = str(validation["name"])
        if name in validated_names:
            raise SkillBuildError(
                f"Duplicate skill frontmatter name across catalog sources: {name}"
            )
        validated_names.add(name)
        output = output_directory / f"{name}.skill.zip"
        validated.append((validation, output))

    expected_names = {output.name for _validation, output in validated}
    for stale in sorted(output_directory.glob("*.skill.zip")):
        if stale.name not in expected_names:
            stale.unlink()

    results: list[dict[str, object]] = []
    for source, (_validation, output) in zip(sources, validated):
        results.append(build_skill_package(source, output))
    return {
        "ok": True,
        "output_root": str(output_directory),
        "skills": results,
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="Build all or one skill package")
    build.add_argument(
        "--source",
        default=str(DEFAULT_SOURCE_ROOT),
        help="Skill source directory or skill source root",
    )
    build.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_ROOT),
        help="Skill ZIP output or output directory",
    )
    build.add_argument("--json", action="store_true")

    validate = subparsers.add_parser("validate", help="Validate skill source or ZIP")
    validate.add_argument("source")
    validate.add_argument("--json", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "build":
            source = Path(args.source).expanduser()
            if not source.is_absolute():
                source = Path.cwd() / source
            source = source.resolve()
            output = Path(args.output).expanduser()
            if not output.is_absolute():
                output = Path.cwd() / output
            output = output.resolve()
            if source.is_dir() and (source / "SKILL.md").is_file():
                validation = validate_skill_source(source)
                name = str(validation["name"])
                destination = output
                if output.exists() and output.is_dir():
                    destination = output / f"{name}.skill.zip"
                elif output.suffix.lower() != ".zip":
                    destination = output / f"{name}.skill.zip"
                result = build_skill_package(source, destination)
            else:
                result = build_all_skill_packages(source, output)
        else:
            source_path = Path(args.source).expanduser()
            if not source_path.is_absolute():
                source_path = Path.cwd() / source_path
            source_path = source_path.resolve()
            if source_path.is_dir():
                result = validate_skill_source(source_path)
                result = {key: value for key, value in result.items() if key != "staged"}
                result["ok"] = True
            else:
                result = validate_skill_zip(source_path)
                result["ok"] = True
    except (SkillBuildError, OSError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        result = {"ok": False, "error": str(exc)}
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        if args.command == "build":
            if "skills" in result:
                skills = cast(list[dict[str, object]], result["skills"])
                for skill in skills:
                    print(
                        f"Built {skill['output']} "
                        f"({skill['entries']} entries, {skill['size']} bytes)"
                    )
            else:
                print(
                    f"Built {result['output']} "
                    f"({result['entries']} entries, {result['size']} bytes)"
                )
        else:
            print(f"Skill package validation passed: {source_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
