from __future__ import annotations

import json
from pathlib import Path

from tools.analyze_flow_package import (
    _flatten_actions,
    analyze_package,
    generate_mermaid,
    parse_flow_definition,
)
from tools.render_mermaid import render_mermaid

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = PROJECT_ROOT / "fixtures" / "bare-flow.json"


def test_mermaid_starts_with_flowchart_td_and_trigger() -> None:
    report = analyze_package(FIXTURE)

    assert report["mermaid"].startswith("flowchart TD")
    assert "Trigger: When_a_Dataverse_row_is_added_or_modified" in report["mermaid"]
    assert "Start:" not in report["mermaid"]


def test_mermaid_contains_container_subgraphs_and_branches() -> None:
    report = analyze_package(FIXTURE)
    mermaid = report["mermaid"]

    assert "subgraph scope_" in mermaid
    assert "subgraph if_" in mermaid
    assert "subgraph foreach_" in mermaid
    assert "True" in mermaid
    assert "False" in mermaid
    assert "Foreach actions" in mermaid


def test_mermaid_labels_run_after_statuses() -> None:
    report = analyze_package(FIXTURE)
    mermaid = report["mermaid"]

    assert "|Succeeded|" in mermaid
    assert "Succeeded, TimedOut" in mermaid
    assert "Succeeded, Skipped" in mermaid


def test_switch_container_renderer() -> None:
    definition = {
        "triggers": {
            "When_changed": {
                "type": "Recurrence",
                "inputs": {},
            }
        },
        "actions": {
            "Choose_Path": {
                "type": "Switch",
                "runAfter": {},
                "cases": {
                    "A": {
                        "actions": {
                            "Case_Action": {
                                "type": "Compose",
                                "runAfter": {},
                            }
                        }
                    }
                },
                "default": {
                    "actions": {
                        "Default_Action": {
                            "type": "Scope",
                            "runAfter": {},
                            "actions": {},
                        }
                    }
                },
            }
        },
    }
    flow = parse_flow_definition(definition, fallback_name="Switch Test")
    assert flow is not None
    mermaid = generate_mermaid(flow)

    assert "subgraph switch_" in mermaid
    assert "Case A" in mermaid
    assert "Default" in mermaid
    flattened_names = {action["name"] for action in _flatten_actions(flow["actions"])}
    assert {"Choose_Path", "Case_Action", "Default_Action"} <= flattened_names


def test_render_mermaid_accepts_json_report() -> None:
    report = analyze_package(FIXTURE)
    scratch = PROJECT_ROOT / "fixtures" / "report-render-test.json"
    scratch.write_text(json.dumps(report), encoding="utf-8")
    try:
        mermaid = render_mermaid(scratch)
    finally:
        scratch.unlink(missing_ok=True)

    assert mermaid.startswith("flowchart TD")


def test_run_after_predecessor_can_appear_after_child() -> None:
    definition = {
        "triggers": {
            "When_started": {
                "type": "Recurrence",
            }
        },
        "actions": {
            "LaterChild": {
                "type": "Compose",
                "runAfter": {"EarlierParent": ["Succeeded"]},
            },
            "EarlierParent": {
                "type": "Compose",
                "runAfter": {},
            },
        },
    }
    flow = parse_flow_definition(definition, fallback_name="Forward RunAfter")
    assert flow is not None
    mermaid = generate_mermaid(flow)

    assert "EarlierParent" in mermaid
    assert "LaterChild" in mermaid
    assert "|Succeeded|" in mermaid
