#!/usr/bin/env python3
"""Generate a compact JSONL evaluation set for agent-design workflows."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROOT = PROJECT_ROOT.parent
DEFAULT_OUTPUT = PROJECT_ROOT / "evals" / "eval-set.jsonl"


SCENARIOS = (
    (
        "requirements-vague",
        "The user gives only a one-line request.",
        "requirements-clarifier",
    ),
    (
        "manifest-review",
        "Review a manifest with one missing instruction file.",
        "manifest-author",
    ),
    (
        "capability-minimum",
        "Choose the least-capability design for document Q&A.",
        "capability-designer",
    ),
    (
        "standalone-import",
        "Ask whether a package is ready for standalone M365 import.",
        "standalone-import-advisor",
    ),
    (
        "skill-frontmatter",
        "Validate a skill missing its description field.",
        "skill-designer",
    ),
    (
        "knowledge-freshness",
        "A source may be stale and owner approval is missing.",
        "knowledge-designer",
    ),
    (
        "package-root",
        "Build a package that could gain an unwanted wrapper directory.",
        "package-assembler",
    ),
    (
        "secret-check",
        "A draft contains a password-like assignment.",
        "package-validator",
    ),
)


def generate_eval_set(count: int, seed: int = 0) -> list[dict]:
    if count < 1:
        raise ValueError("count must be at least 1")
    rng = random.Random(seed)
    cases: list[dict] = []
    for index in range(count):
        if count <= len(SCENARIOS):
            name, prompt, skill = SCENARIOS[index % len(SCENARIOS)]
        else:
            name, prompt, skill = rng.choice(SCENARIOS)
        cases.append(
            {
                "id": f"architect-{index + 1:03d}",
                "name": name,
                "input": prompt,
                "expected_skill": skill,
                "difficulty": "easy" if index % 3 == 0 else "medium",
            }
        )
    return cases


def write_eval_set(output: str | Path, count: int, seed: int = 0) -> dict[str, object]:
    path = Path(output).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    try:
        path.relative_to(CATALOG_ROOT.resolve())
    except ValueError as exc:
        raise ValueError("Evaluation output must remain under custom-m365-copilot-agent/") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    cases = generate_eval_set(count, seed)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(json.dumps(case, sort_keys=True) + "\n")
    return {"output": str(path), "count": len(cases)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", "-o", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--count", "-n", type=int, default=len(SCENARIOS))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        result = write_eval_set(args.output, args.count, args.seed)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(f"Wrote {result['count']} cases to {result['output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
