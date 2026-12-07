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

SOURCE_ONLY_DIRS = {
    ".git",
    ".github",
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
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|client[_-]?secret|password|passwd)\b\s*[:=]\s*[^\s,]{8,}"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)
MACRO_PATTERN = re.compile(r"\$\{\{\s*([^{}]+?)\s*\}\}|\{\{\s*([^{}]+?)\s*\}\}")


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


def find_secrets(files: Iterable[tuple[str, bytes]]) -> list[str]:
    findings: list[str] = []
    for name, data in files:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(name)
                break
    return findings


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

    names = [name for name, _, _ in staged]
    if len(names) != len(set(names)):
        raise BuildError("Duplicate archive entries detected")
    if "manifest.json" not in names:
        raise BuildError("manifest.json must be at the archive root")

    secret_hits = find_secrets(secret_sources)
    if secret_hits:
        raise BuildError(
            "Secret-like content detected in: " + ", ".join(sorted(secret_hits))
        )

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name, data, _text in staged:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100644 & 0xFFFF) << 16
            archive.writestr(info, data)

    return {
        "source": str(source_dir),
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
        "--json", action="store_true", help="Emit machine-readable JSON"
    )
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
    except (BuildError, OSError, zipfile.BadZipFile) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps({"ok": True, **result}, sort_keys=True))
    else:
        print(
            f"Built {result['output']} "
            f"({result['entries']} entries, {result['size']} bytes)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
