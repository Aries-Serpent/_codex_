#!/usr/bin/env python3
"""Build the app package and standalone ZIP-solution-inspector skill."""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = PROJECT_ROOT / "appPackage"
DEFAULT_OUTPUT = DEFAULT_SOURCE / "build" / "power-automate-d365-flow-expert.zip"
DEFAULT_SKILL_OUTPUT = (
    PROJECT_ROOT / "dist" / "power-automate-d365-flow-expert.skill.zip"
)

MACRO_PATTERN = re.compile(
    r"\$\[file\(\s*['\"]([^'\"]+)['\"]\s*\)\]",
)
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|client[_-]?secret|password|passwd)"
        r"\b\s*[:=]\s*[^\s,]{8,}"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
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
            raise BuildError(
                f"Instruction macro resolves outside agent directory: {raw}"
            ) from exc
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


def write_deterministic_zip(
    output: Path,
    staged: Iterable[tuple[str, bytes]],
) -> dict[str, object]:
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = list(staged)
    names = [name for name, _ in entries]
    if len(names) != len(set(names)):
        raise BuildError("Duplicate archive entries detected")

    secret_hits = find_secrets(entries)
    if secret_hits:
        raise BuildError(
            "Secret-like content detected in: " + ", ".join(sorted(secret_hits))
        )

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
    excluded_names = {
        "build",
        "dist",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".git",
    }

    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise BuildError(
                f"Symlinks are prohibited in app package: "
                f"{path.relative_to(source_dir).as_posix()}"
            )
        relative = path.relative_to(source_dir)
        if any(part in excluded_names for part in relative.parts):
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
        staged.append((relative.as_posix(), data))

    names = [name for name, _ in staged]
    if "manifest.json" not in names:
        raise BuildError("manifest.json must be at the ZIP root")

    result = write_deterministic_zip(output_path, staged)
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
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise BuildError(
                f"Symlinks are prohibited in standalone skill: "
                f"{path.relative_to(skill_dir).as_posix()}"
            )
        relative = path.relative_to(skill_dir)
        staged.append((relative.as_posix(), path.read_bytes()))

    names = [name for name, _ in staged]
    if "SKILL.md" not in names:
        raise BuildError("Standalone skill ZIP must contain root SKILL.md")
    return write_deterministic_zip(output_path, staged)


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
        skill_source = (
            resolve_source(args.source) / "agents" / "skills" / "zip-solution-inspector"
        )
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
