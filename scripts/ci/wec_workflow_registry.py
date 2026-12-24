"""Canonical Workflow Execution Checklist workflow registry."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = REPO_ROOT / "configs" / "ci" / "wec_workflow_registry.json"


def load_workflow_registry(path: Path | None = None) -> dict:
    registry_path = path or REGISTRY_PATH
    if not registry_path.exists():
        raise FileNotFoundError(f"WEC workflow registry missing: {registry_path}")
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("workflows"), list):
        raise ValueError("WEC workflow registry has invalid schema")
    return payload


def wec_items(path: Path | None = None) -> list[tuple[str, str, bool]]:
    registry = load_workflow_registry(path)
    items: list[tuple[str, str, bool]] = []
    seen: set[str] = set()
    for workflow in registry["workflows"]:
        filename = str(workflow.get("filename", "")).strip()
        label = str(workflow.get("label", "")).strip()
        always_required = bool(workflow.get("always_required", False))
        if not filename or not label:
            raise ValueError("WEC registry entry requires filename and label")
        if filename in seen:
            raise ValueError(f"Duplicate WEC workflow filename: {filename}")
        seen.add(filename)
        items.append((filename, label, always_required))
    return items


def wec_never_check(path: Path | None = None) -> frozenset[str]:
    registry = load_workflow_registry(path)
    return frozenset(
        str(workflow["filename"])
        for workflow in registry["workflows"]
        if workflow.get("never_auto_checked", False)
    )


def wec_autonomous_auto_check(path: Path | None = None) -> frozenset[str]:
    registry = load_workflow_registry(path)
    return frozenset(
        str(workflow["filename"])
        for workflow in registry["workflows"]
        if workflow.get("section") == "auto_approve"
    )


def wec_merge_required(path: Path | None = None) -> frozenset[str]:
    registry = load_workflow_registry(path)
    return frozenset(
        str(workflow["filename"])
        for workflow in registry["workflows"]
        if workflow.get("always_required", False) or workflow.get("section") == "auto_approve"
    )


def validate_registry(path: Path | None = None) -> dict:
    registry = load_workflow_registry(path)
    workflows = registry["workflows"]
    filenames = [str(item["filename"]) for item in workflows]
    return {
        "valid": len(filenames) == len(set(filenames)),
        "count": len(filenames),
        "workflows": filenames,
    }
