from __future__ import annotations

import json
import stat
import zipfile
from pathlib import Path

import pytest

from tools.analyze_flow_package import (
    PackageSecurityError,
    analyze_package,
    read_safe_zip,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT_ROOT / "fixtures"


def test_solution_export_fixture() -> None:
    report = analyze_package(FIXTURES / "solution-export.zip")

    assert report["source_format"] == "solution_export"
    assert report["flow_name"] == "Customer Service Synthetic Case Flow"
    assert report["flow_count"] == 1
    assert report["triggers"]
    assert report["actions"]
    assert any(action["type"] == "Scope" for action in report["actions"])
    assert any(action["type"] == "If" for action in report["actions"])
    assert any(action["type"] == "Foreach" for action in report["actions"])
    assert "flowchart TD" in report["mermaid"]


def test_legacy_package_fixture() -> None:
    report = analyze_package(FIXTURES / "legacy-flow-package.zip")

    assert report["source_format"] == "legacy_package"
    assert report["flow_name"] == "Legacy Customer Service Synthetic Flow"
    assert report["triggers"]
    assert any(
        connection["name"] == "shared_commondataverse" for connection in report["connections"]
    )


def test_bare_flow_fixture() -> None:
    report = analyze_package(FIXTURES / "bare-flow.json")

    assert report["source_format"] == "bare_definition"
    assert report["flow_name"] == "bare-flow"
    names = {action["name"] for action in report["actions"]}
    types = {action["type"] for action in report["actions"]}
    assert names >= {
        "Initialize_Case_Context",
        "Prepare_Response",
        "Check_Priority",
        "Loop_Notifications",
        "Finish",
    }
    assert types >= {"InitializeVariable", "Scope", "If", "Foreach"}


def test_loose_wrapper_variant() -> None:
    bare = json.loads((FIXTURES / "bare-flow.json").read_text(encoding="utf-8"))
    wrapper = {"name": "Loose Synthetic Flow", "definition": bare}
    scratch = FIXTURES / "loose-wrapper-test.json"
    scratch.write_text(json.dumps(wrapper), encoding="utf-8")
    try:
        report = analyze_package(scratch)
    finally:
        scratch.unlink(missing_ok=True)

    assert report["source_format"] == "loose_definition"
    assert report["flow_name"] == "Loose Synthetic Flow"


def test_connection_display_name_redaction() -> None:
    report = analyze_package(FIXTURES / "bare-flow.json")
    dumped = json.dumps(report)

    assert "Synthetic Dataverse Connection" not in dumped
    assert "Synthetic Teams Connection" not in dumped
    assert "[REDACTED]" in dumped


@pytest.mark.parametrize("unsafe_name", ["../escape.json", "/absolute.json", "C:/escape.json"])
def test_absolute_or_traversal_zip_is_rejected(unsafe_name: str) -> None:
    scratch = PROJECT_ROOT / "fixtures" / "unsafe-zip-test.zip"
    try:
        with zipfile.ZipFile(scratch, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(unsafe_name, '{"actions": {}}')
        with pytest.raises(PackageSecurityError):
            read_safe_zip(scratch)
    finally:
        scratch.unlink(missing_ok=True)


def test_symlink_zip_is_rejected() -> None:
    scratch = PROJECT_ROOT / "fixtures" / "symlink-zip-test.zip"
    try:
        with zipfile.ZipFile(scratch, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            info = zipfile.ZipInfo("link.json")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "escape-target")
        with pytest.raises(PackageSecurityError):
            read_safe_zip(scratch)
    finally:
        scratch.unlink(missing_ok=True)


def test_generic_nested_container_and_multiple_flow_candidates() -> None:
    scratch = PROJECT_ROOT / "fixtures" / "nested-multi-flow-test.zip"
    try:
        with zipfile.ZipFile(scratch, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "workflows/first.json",
                json.dumps(
                    {
                        "triggers": {"When_started": {"type": "Recurrence"}},
                        "actions": {
                            "Repeat_Until_Ready": {
                                "type": "Do Until",
                                "runAfter": {},
                                "actions": {
                                    "Inner_Compose": {
                                        "type": "Compose",
                                        "runAfter": {},
                                    }
                                },
                            }
                        },
                    }
                ),
            )
            archive.writestr(
                "workflows/second.json",
                json.dumps(
                    {
                        "triggers": {"Second_started": {"type": "Recurrence"}},
                        "actions": {"Second_Action": {"type": "Compose"}},
                    }
                ),
            )

        report = analyze_package(scratch)
        assert report["source_format"] == "solution_export"
        assert report["flow_count"] == 2
        assert any(action["type"] == "Do Until" for action in report["actions"])
        assert "Inner_Compose" in json.dumps(report)
    finally:
        scratch.unlink(missing_ok=True)


def test_secret_environment_and_parameter_values_are_redacted() -> None:
    scratch = PROJECT_ROOT / "fixtures" / "secret-values-test.json"
    try:
        scratch.write_text(
            json.dumps(
                {
                    "triggers": {"When_started": {"type": "Recurrence"}},
                    "actions": {"Compose": {"type": "Compose", "runAfter": {}}},
                    "parameters": {
                        "ClientSecret": {
                            "type": "SecureString",
                            "defaultValue": "hunter2",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        report = analyze_package(scratch)
        dumped = json.dumps(report)
        assert "hunter2" not in dumped
        assert "[REDACTED]" in dumped
    finally:
        scratch.unlink(missing_ok=True)
