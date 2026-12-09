#!/usr/bin/env python3
"""Create a small declarative-agent workspace from a built-in template."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROOT = PROJECT_ROOT.parent
TEMPLATES = PROJECT_ROOT / "templates"
FIXED_GUID = "f2b0b3c4-9d4a-4e22-9fbd-2cf5c1a84df1"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "m365-agent"


def create_agent(
    name: str,
    destination: str | Path,
    *,
    template: str = "basic-agent",
    guid: str | None = None,
) -> dict[str, str]:
    template_dir = TEMPLATES / template
    if not template_dir.is_dir():
        raise FileNotFoundError(f"Unknown template: {template}")
    source_manifest = template_dir / "agent.json"
    if not source_manifest.is_file():
        raise FileNotFoundError(f"Template is missing agent.json: {template_dir}")

    if guid is None:
        generated_guid = str(uuid.uuid4())
    else:
        try:
            generated_guid = str(uuid.UUID(guid))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError(f"GUID must be a valid UUID: {guid}") from exc

    manifest = json.loads(source_manifest.read_text(encoding="utf-8"))
    manifest["id"] = generated_guid
    manifest["name"] = name[:30].strip() or "M365 Copilot Agent"

    destination_root = Path(destination).expanduser().resolve()
    try:
        destination_root.relative_to(CATALOG_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(
            "Generated agent destination must remain under custom-m365-copilot-agent/"
        ) from exc
    output_dir = destination_root / slugify(name)
    output_dir.mkdir(parents=True, exist_ok=False)

    instruction = template_dir / "instruction.txt"
    if instruction.is_file():
        instruction_text = instruction.read_text(encoding="utf-8")
        (output_dir / "instruction.txt").write_text(instruction_text, encoding="utf-8")
    else:
        instruction_text = (
            f"You are {name}. Follow approved scope and acceptance criteria.\n"
        )
        (output_dir / "instruction.txt").write_text(instruction_text, encoding="utf-8")
    if len(instruction_text) > 8000:
        raise ValueError("Template instructions exceed 8000 characters")
    manifest["instructions"] = instruction_text
    (output_dir / "agent.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    knowledge = template_dir / "knowledge"
    if knowledge.is_dir():
        shutil.copytree(knowledge, output_dir / "knowledge", dirs_exist_ok=False)
    return {
        "name": name,
        "template": template,
        "guid": generated_guid,
        "destination": str(output_dir),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?", default="M365 Copilot Agent")
    parser.add_argument(
        "--template",
        choices=sorted(path.name for path in TEMPLATES.iterdir() if path.is_dir()),
        default="basic-agent",
    )
    parser.add_argument(
        "--destination",
        "-d",
        default=str(PROJECT_ROOT / "generated"),
        help="Parent directory for the generated agent folder",
    )
    parser.add_argument("--guid", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        result = create_agent(
            args.name,
            args.destination,
            template=args.template,
            guid=args.guid,
        )
    except (OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(f"Created {result['destination']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
