#!/usr/bin/env python3
"""Print or create a small scoped scaffold contract for this agent."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROOT = PROJECT_ROOT.parent
FIXED_GUID = "8cb03b18-6e8d-4d8a-b5e6-9130f47d7c24"
EXPECTED_SKILLS = (
    "zip-solution-inspector",
    "flow-definition-parser",
    "mermaid-flow-designer",
    "d365-customer-service-advisor",
    "connection-and-environment-mapper",
    "solution-dependency-reviewer",
    "flow-improvement-reviewer",
    "deployment-validation-guide",
)


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "power-automate-d365-flow-expert"


def normalize_declared_name(name: str) -> str:
    return str(name).strip()[:30].strip() or "Power Automate D365 Expert"


def scaffold_contract(name: str) -> dict[str, object]:
    declared_name = normalize_declared_name(name)
    return {
        "name": declared_name,
        "fixed_guid": FIXED_GUID,
        "declarative_schema": "v1.9",
        "agent_skills": list(EXPECTED_SKILLS),
        "instructions_source": "inline",
        "code_interpreter": True,
        "embedded_knowledge": False,
        "live_actions": False,
        "live_plugin_endpoints": False,
    }


def update_localization_names(
    app_package: Path,
    app_manifest: dict[str, object],
    declared_name: str,
) -> None:
    """Update manifest localization entries alongside the declared app name."""
    app_package_root = app_package.resolve()
    localization_files = {app_package_root / "loc" / "en-US.json"}

    localization_info = app_manifest.get("localizationInfo")
    if isinstance(localization_info, dict):
        additional_languages = localization_info.get("additionalLanguages")
        if isinstance(additional_languages, list):
            for entry in additional_languages:
                if not isinstance(entry, dict):
                    continue
                file_name = entry.get("file")
                if not isinstance(file_name, str) or not file_name:
                    continue
                relative = Path(file_name)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError(f"Localization file must stay under appPackage: {file_name}")
                target = (app_package_root / relative).resolve()
                try:
                    target.relative_to(app_package_root)
                except ValueError as exc:
                    raise ValueError(
                        f"Localization file must stay under appPackage: {file_name}"
                    ) from exc
                localization_files.add(target)

    for localization_path in sorted(localization_files):
        if not localization_path.is_file():
            continue
        localization = json.loads(localization_path.read_text(encoding="utf-8"))
        localization["name.short"] = declared_name
        localization["name.full"] = declared_name
        localization_path.write_text(
            json.dumps(localization, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )


def copy_scaffold(
    name: str,
    destination: str | Path,
) -> dict[str, object]:
    destination_root = Path(destination).expanduser()
    if not destination_root.is_absolute():
        destination_root = Path.cwd() / destination_root
    destination_root = destination_root.resolve()

    catalog_root = CATALOG_ROOT.resolve()
    if destination_root != catalog_root:
        raise ValueError(
            "Destination must be the direct custom-m365-copilot-agent catalog root "
            "to preserve copied catalog-relative helpers"
        )

    declared_name = normalize_declared_name(name)
    output_dir = destination_root / slugify(declared_name)
    if output_dir.exists():
        raise FileExistsError(f"Scaffold destination already exists: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)

    excluded = {
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "__pycache__",
        "build",
        "dist",
    }

    def ignore(directory: str, names: list[str]) -> set[str]:
        del directory
        return {name for name in names if name in excluded}

    shutil.copytree(PROJECT_ROOT, output_dir, ignore=ignore)

    app_manifest_path = output_dir / "appPackage" / "manifest.json"
    if app_manifest_path.is_file():
        app_manifest = json.loads(app_manifest_path.read_text(encoding="utf-8"))
        app_manifest["name"]["short"] = declared_name
        app_manifest["name"]["full"] = declared_name
        app_manifest["id"] = FIXED_GUID
        app_manifest_path.write_text(
            json.dumps(app_manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        update_localization_names(
            output_dir / "appPackage",
            app_manifest,
            declared_name,
        )

    agent_manifest_path = (
        output_dir / "appPackage" / "agents" / "power-automate-d365-flow-expert.json"
    )
    if agent_manifest_path.is_file():
        agent_manifest = json.loads(agent_manifest_path.read_text(encoding="utf-8"))
        agent_manifest["id"] = FIXED_GUID
        agent_manifest["name"] = declared_name
        agent_manifest_path.write_text(
            json.dumps(agent_manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    copied_instruction = output_dir / "instruction.txt"
    if copied_instruction.is_file():
        copied_instruction.unlink()

    return {
        "name": declared_name,
        "destination": str(output_dir),
        **scaffold_contract(name),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "name",
        nargs="?",
        default="Power Automate D365 Expert",
    )
    parser.add_argument(
        "--destination",
        "-d",
        help=(
            "Optional destination catalog root; copy scaffolds are allowed "
            "only at the custom-m365-copilot-agent/ root"
        ),
    )
    parser.add_argument(
        "--print-contract",
        action="store_true",
        help="Print the scaffold contract without copying",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        if args.destination and not args.print_contract:
            result = copy_scaffold(args.name, args.destination)
        else:
            result = scaffold_contract(args.name)
    except (OSError, ValueError, json.JSONDecodeError, FileExistsError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps({"ok": True, **result}, sort_keys=True))
    elif "destination" in result:
        print(f"Created {result['destination']}")
    else:
        print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
