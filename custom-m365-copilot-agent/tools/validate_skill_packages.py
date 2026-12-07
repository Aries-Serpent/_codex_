#!/usr/bin/env python3
"""Validate standalone M365 Copilot skill sources and upload ZIP packages."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import cast

try:
    from .build_skill_packages import (
        SkillBuildError,
        discover_skill_sources,
        validate_skill_source,
        validate_skill_zip,
    )
except ImportError:
    from build_skill_packages import (  # type: ignore[no-redef]
        SkillBuildError,
        discover_skill_sources,
        validate_skill_source,
        validate_skill_zip,
    )


def validate_catalog(
    source_root: str | Path,
    zip_root: str | Path,
) -> dict[str, object]:
    sources = discover_skill_sources(source_root)
    zip_directory = Path(zip_root).resolve()
    findings: list[dict[str, str]] = []
    results: list[dict[str, object]] = []

    for source in sources:
        try:
            source_result = validate_skill_source(source)
            results.append({key: value for key, value in source_result.items() if key != "staged"})
        except SkillBuildError as exc:
            findings.append(
                {
                    "category": "source",
                    "path": str(source),
                    "message": str(exc),
                }
            )
            continue
        name = str(source_result["name"])
        zip_path = zip_directory / f"{name}.skill.zip"
        if not zip_path.is_file():
            findings.append(
                {
                    "category": "artifact",
                    "path": str(zip_path),
                    "message": "Built skill ZIP is missing",
                }
            )
            continue
        try:
            zip_result = validate_skill_zip(zip_path)
            results.append(zip_result)
        except SkillBuildError as exc:
            findings.append(
                {
                    "category": "zip",
                    "path": str(zip_path),
                    "message": str(exc),
                }
            )

    return {
        "ok": not findings,
        "findings": findings,
        "sources": len(sources),
        "validated": len(results),
        "zip_root": str(zip_directory),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        nargs="?",
        default=str(Path(__file__).resolve().parents[1] / "skills"),
    )
    parser.add_argument(
        "--zip-root",
        default=str(Path(__file__).resolve().parents[1] / "dist" / "skills"),
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        source_path = Path(args.source).resolve()
        if source_path.is_dir():
            result = validate_catalog(source_path, args.zip_root)
        else:
            if source_path.suffix.lower() == ".zip":
                validation = validate_skill_zip(source_path)
                result = {"ok": True, "validated": 1, "results": [validation]}
            else:
                validation = validate_skill_source(source_path)
                validation = {key: value for key, value in validation.items() if key != "staged"}
                result = {"ok": True, "validated": 1, "results": [validation]}
    except (SkillBuildError, OSError, ValueError) as exc:
        result = {
            "ok": False,
            "findings": [{"category": "validator", "path": str(args.source), "message": str(exc)}],
        }

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        if bool(result["ok"]):
            print("Skill package validation passed")
        else:
            print("Skill package validation found findings:")
            findings = cast(list[dict[str, str]], result["findings"])
            for finding in findings:
                print(f"- [{finding['category']}] " f"{finding['path']}: {finding['message']}")
    return 0 if bool(result["ok"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
