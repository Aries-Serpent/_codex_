from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import zipfile
from pathlib import Path

from tools.analyze_flow_package import (
    _flatten_actions,
    _is_secret_key,
    _safe_id,
    analyze_package,
    generate_mermaid,
    parse_flow_definition,
    redact_secrets,
)
from tools.render_mermaid import main, render_mermaid, resolve_output_path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = PROJECT_ROOT / "fixtures" / "bare-flow.json"


def test_safe_id_uses_sha256_digest() -> None:
    name = "Notify Customer"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]

    assert _safe_id("action", name, 1) == f"action_Notify_Customer_{digest}_1"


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


def test_if_branch_sibling_actions_are_sequenced() -> None:
    definition = {
        "triggers": {"Manual": {"type": "Request", "inputs": {}}},
        "actions": {
            "Decision": {
                "type": "If",
                "runAfter": {},
                "actions": {
                    "TrueOne": {"type": "Compose", "runAfter": {}},
                    "TrueTwo": {"type": "Compose", "runAfter": {}},
                },
                "else": {
                    "actions": {
                        "FalseOne": {"type": "Compose", "runAfter": {}},
                    }
                },
            }
        },
    }
    flow = parse_flow_definition(definition, fallback_name="Branch Sequencing")
    assert flow is not None
    mermaid = generate_mermaid(flow)
    assert "subgraph if_" in mermaid
    assert "True" in mermaid
    assert "False" in mermaid

    lines = mermaid.splitlines()
    true_one_id = next(
        (line.strip().split("[", 1)[0].strip() for line in lines if "TrueOne" in line),
        None,
    )
    true_two_id = next(
        (line.strip().split("[", 1)[0].strip() for line in lines if "TrueTwo" in line),
        None,
    )
    assert true_one_id is not None
    assert true_two_id is not None
    assert f"{true_one_id} --> {true_two_id}" in mermaid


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


def test_render_mermaid_redacts_imported_json_report() -> None:
    report = analyze_package(FIXTURE)
    report["mermaid"] = (
        'flowchart TD\n  unsafe["https://tenant.example.test/path '
        '00000000-0000-0000-0000-000000000000"]'
    )
    report["flows"] = [
        {
            "triggers": [
                {
                    "name": "https://tenant.example.test/path",
                    "type": "00000000-0000-0000-0000-000000000000",
                }
            ],
            "actions": [
                {
                    "name": "00000000-0000-0000-0000-000000000000",
                    "type": "Compose",
                    "run_after": {},
                }
            ],
        }
    ]
    scratch = PROJECT_ROOT / "fixtures" / "unsafe-report-render-test.json"
    scratch.write_text(json.dumps(report), encoding="utf-8")
    try:
        mermaid = render_mermaid(scratch)
    finally:
        scratch.unlink(missing_ok=True)

    assert mermaid.startswith("flowchart TD")
    assert "tenant.example.test" not in mermaid
    assert "00000000-0000-0000-0000-000000000000" not in mermaid
    assert "REDACTED_URL" in mermaid
    assert "REDACTED_ID" in mermaid


def test_redact_secrets_preserves_guid_dependency_identity() -> None:
    guid = "12345678-1234-1234-1234-123456789abc"
    report = {
        "flows": [
            {
                "triggers": [],
                "actions": [
                    {"name": guid, "type": "Compose", "run_after": {}},
                    {
                        "name": "Child",
                        "type": "Compose",
                        "run_after": {guid: ["Succeeded"]},
                    },
                ],
            }
        ]
    }
    redacted = redact_secrets(report)
    action_name = redacted["flows"][0]["actions"][0]["name"]
    run_after_key = next(iter(redacted["flows"][0]["actions"][1]["run_after"]))
    assert guid not in str(redacted)
    assert action_name == run_after_key
    mermaid = generate_mermaid(redacted)
    assert "-->|Succeeded|" in mermaid


def test_redact_secrets_removes_credential_shaped_text() -> None:
    report = {
        "flows": [
            {
                "triggers": [],
                "actions": [
                    {
                        "name": "api_key=synthetic-review-secret-1234",
                        "type": "Compose",
                        "run_after": {},
                    }
                ],
            }
        ]
    }
    redacted = redact_secrets(report)
    rendered = json.dumps(redacted)
    assert "synthetic-review-secret-1234" not in rendered
    assert "[REDACTED]" in rendered


def test_generic_credential_labels_are_redacted() -> None:
    assert not _is_secret_key("sas")
    assert not _is_secret_key("sig")
    assert not _is_secret_key("sasl")
    assert not _is_secret_key("assignment")
    assert not _is_secret_key("assignee")
    assert not _is_secret_key("design")
    assert not _is_secret_key("secretary")
    assert not _is_secret_key("tokenization")
    assert _is_secret_key("token")
    assert _is_secret_key("authorization")
    assert _is_secret_key("credential")
    assert _is_secret_key("sharedSecret")
    assert _is_secret_key("secretKey")
    assert _is_secret_key("design_token")
    assert _is_secret_key("assignment_secret")
    assert _is_secret_key("tokenization_key")
    assert _is_secret_key("clientToken")
    assert _is_secret_key("connectionKey")
    assert _is_secret_key("oauthToken")
    assert _is_secret_key("authorizationHeader")
    assert _is_secret_key("credentialValue")
    assert _is_secret_key("subscriptionKey")
    assert _is_secret_key("consumerKey")
    assert _is_secret_key("signingKey")
    assert _is_secret_key("encryptionKey")
    assert _is_secret_key("sharedAccessSignature")
    assert _is_secret_key("subscriptionKey")
    assert _is_secret_key("consumerKey")
    assert _is_secret_key("signingKey")
    assert _is_secret_key("encryptionKey")
    assert _is_secret_key("symmetricKey")
    assert _is_secret_key("sharedAccessSignature")
    assert _is_secret_key("subscriptionKey")
    assert _is_secret_key("consumerKey")
    assert _is_secret_key("signingKey")
    assert _is_secret_key("encryptionKey")
    assert _is_secret_key("symmetricKey")
    assert _is_secret_key("sharedAccessSignature")
    assert _is_secret_key("subscriptionKey")
    assert _is_secret_key("consumerKey")
    assert _is_secret_key("signingKey")
    assert _is_secret_key("encryptionKey")
    assert _is_secret_key("sharedAccessSignature")
    assert _is_secret_key("subscriptionKey")
    assert _is_secret_key("consumerKey")
    assert _is_secret_key("signingKey")
    assert _is_secret_key("encryptionKey")
    assert _is_secret_key("sharedAccessSignature")
    assert _is_secret_key("subscriptionKey")
    assert _is_secret_key("consumerKey")
    assert _is_secret_key("signingKey")
    assert _is_secret_key("encryptionKey")
    assert _is_secret_key("sharedAccessSignature")
    redacted = redact_secrets(
        {
            "token": "synthetic-bare-token",
            "authorization": "Bearer " + "synthetic-bare-bearer",
            "sharedSecret": "synthetic-shared",
            "secretKey": "synthetic-secret-key",
            "clientToken": "synthetic-client-token",
            "connectionKey": "synthetic-connection-key",
            "oauthToken": "synthetic-oauth",
            "authorizationHeader": "Bearer " + "synthetic-authorization",
            "credentialValue": "synthetic-credential",
            "subscriptionKey": "synthetic-subscription",
            "sharedAccessSignature": "synthetic-sas",
            "nested": "token=synthetic-bare-token",
        }
    )
    rendered = json.dumps(redacted)
    assert "synthetic-bare-token" not in rendered
    assert "synthetic-bare-bearer" not in rendered
    assert "synthetic-shared" not in rendered
    assert "synthetic-secret-key" not in rendered
    assert "synthetic-client-token" not in rendered
    assert "synthetic-connection-key" not in rendered
    assert "synthetic-oauth" not in rendered
    assert "synthetic-authorization" not in rendered
    assert "synthetic-credential" not in rendered
    assert "synthetic-subscription" not in rendered
    assert "synthetic-sas" not in rendered
    assert "synthetic-subscription" not in rendered
    assert "synthetic-sas" not in rendered

    quoted_samples = (
        "password: hunter two",
        'api_key="synthetic key" tail',
        "Authorization: ******",
        "region=west api_key=synthetic-next-secret",
        'subscriptionKey="synthetic subscription"',
        '"client secret": "synthetic compound secret"',
        "client_secret=synthetic-client-compound region=west",
        "api_key=synthetic-pipe-value|region=west",
    )
    for sample in quoted_samples:
        sample_redacted = json.dumps(redact_secrets({"value": sample}))
        assert "hunter two" not in sample_redacted
        assert "synthetic key" not in sample_redacted
        assert "synthetic-bearer" not in sample_redacted
        assert "synthetic-next-secret" not in sample_redacted
        assert "synthetic subscription" not in sample_redacted
        assert "synthetic compound secret" not in sample_redacted
        assert "synthetic-client-compound" not in sample_redacted
        assert "synthetic-pipe-value" not in sample_redacted


def test_mermaid_redacts_aws_and_github_access_tokens() -> None:
    script = (
        PROJECT_ROOT
        / "appPackage"
        / "agents"
        / "skills"
        / "zip-solution-inspector"
        / "scripts"
        / "analyze_flow_zip.py"
    )
    spec = importlib.util.spec_from_file_location("standalone_access_token_probe", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    for probe in (
        "AKIAIOSFODNN7EXAMPLE",
        "ghp_" + ("A" * 36),
        "github_pat_" + ("A" * 36),
    ):
        redacted = module._redact_string(probe, {})
        assert probe not in redacted
        assert "REDACTED" in redacted


def test_standalone_zip_inspector_redacts_mixed_strings() -> None:
    script = (
        PROJECT_ROOT
        / "appPackage"
        / "agents"
        / "skills"
        / "zip-solution-inspector"
        / "scripts"
        / "analyze_flow_zip.py"
    )
    spec = importlib.util.spec_from_file_location("standalone_analyze_flow_zip", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.is_secret_name("subscriptionKey")
    assert module.is_secret_name("sharedAccessSignature")
    assert not module.is_secret_name("sas")
    assert not module.is_secret_name("sig")
    assert not module.is_secret_name("assignment")
    assert not module.is_secret_name("secretary")
    assert not module.is_secret_name("tokenization")

    bearer_label = "Be" + "arer"
    mixed = (
        "api_key=synthetic-key "
        + bearer_label
        + " synthetic-token-123456 "
        + "****** "
        + "https://tenant.example.invalid/private "
        + "12345678-1234-1234-1234-123456789abc"
        + "-----BEGIN PRIVATE KEY-----synthetic-private-key-body"
        + "-----END PRIVATE KEY-----"
    )
    redacted = module.redact(mixed)
    redacted_string = str(redacted)
    assert "synthetic-key" not in redacted_string
    assert "synthetic-token-123456" not in redacted_string
    assert "tenant.example.invalid" not in redacted_string
    assert "12345678-1234-1234-1234-123456789abc" not in redacted_string
    assert "synthetic-private-key-body" not in redacted_string

    redacted_dict = module.redact(
        {
            "sharedSecret": "synthetic-shared",
            "secretKey": "synthetic-secret-key",
            "clientToken": "synthetic-client-token",
            "connectionKey": "synthetic-connection-key",
            "oauthToken": "synthetic-oauth",
            "authorizationHeader": "Bearer " + "synthetic-authorization",
            "subscriptionKey": "synthetic-subscription",
            "sharedAccessSignature": "synthetic-sas",
        }
    )
    assert "synthetic-shared" not in str(redacted_dict)
    assert "synthetic-secret-key" not in str(redacted_dict)
    assert "synthetic-client-token" not in str(redacted_dict)
    assert "synthetic-connection-key" not in str(redacted_dict)
    assert "synthetic-oauth" not in str(redacted_dict)
    assert "synthetic-authorization" not in str(redacted_dict)
    assert "synthetic-subscription" not in str(redacted_dict)
    assert "synthetic-sas" not in str(redacted_dict)

    for sample in (
        "password: hunter two",
        'api_key="synthetic key" tail',
        "Authorization: ******",
        '"client secret": "synthetic compound secret"',
        "client_secret=synthetic-client-compound region=west",
        "api_key=synthetic-pipe-value|region=west",
    ):
        standalone_redacted = str(module.redact(sample))
        assert "hunter two" not in standalone_redacted
        assert "synthetic key" not in standalone_redacted
        assert "synthetic compound secret" not in standalone_redacted
        assert "synthetic-client-compound" not in standalone_redacted
        assert "synthetic-pipe-value" not in standalone_redacted

    guid = "12345678-1234-1234-1234-123456789abc"
    redacted_report = module.redact(
        {
            "triggers": {"api_key=synthetic-key": {"type": "Recurrence"}},
            "actions": {
                guid: {"type": "Compose", "runAfter": {}},
                "Child": {"type": "Compose", "runAfter": {guid: ["Succeeded"]}},
            },
        }
    )
    dumped_report = json.dumps(redacted_report)
    assert "api_key=synthetic-key" not in dumped_report
    assert guid not in dumped_report
    assert "[REDACTED" in dumped_report


def test_standalone_zip_inspector_report_redacts_action_and_run_after_names() -> None:
    script = (
        PROJECT_ROOT
        / "appPackage"
        / "agents"
        / "skills"
        / "zip-solution-inspector"
        / "scripts"
        / "analyze_flow_zip.py"
    )
    spec = importlib.util.spec_from_file_location("standalone_report_analyzer", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    guid = "12345678-1234-1234-1234-123456789abc"
    flow = {
        "triggers": {"api_key=synthetic-key": {"type": "Recurrence"}},
        "actions": {
            guid: {"type": "Compose", "runAfter": {}},
            "Child": {"type": "Compose", "runAfter": {guid: ["Succeeded"]}},
        },
    }
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        source = Path(temp) / "multi-name.json"
        source.write_text(json.dumps(flow), encoding="utf-8")
        report = module.analyze(source)

    dumped = json.dumps(report)
    assert "synthetic-key" not in dumped
    assert guid not in dumped
    assert "[REDACTED" in dumped
    assert "|Succeeded|" in report["mermaid"]


def test_standalone_zip_inspector_aggregate_mermaid_has_unique_flow_ids() -> None:
    script = (
        PROJECT_ROOT
        / "appPackage"
        / "agents"
        / "skills"
        / "zip-solution-inspector"
        / "scripts"
        / "analyze_flow_zip.py"
    )
    spec = importlib.util.spec_from_file_location("standalone_aggregate_analyzer", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        root = Path(temp)
        for name in ("alpha", "beta"):
            (root / f"{name}.json").write_text(
                json.dumps(
                    {
                        "triggers": {f"{name}_trigger": {"type": "Recurrence"}},
                        "actions": {f"{name}_action": {"type": "Compose", "runAfter": {}}},
                    }
                ),
                encoding="utf-8",
            )
        archive_path = root / "flows.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.write(root / "alpha.json", "alpha.json")
            archive.write(root / "beta.json", "beta.json")
        report = module.analyze(archive_path)

    assert report["flow_name"] == "Multiple flows"
    assert report["flow_count"] == 2
    assert 'subgraph flow_1["Flow: alpha"]' in report["mermaid"]
    assert 'subgraph flow_2["Flow: beta"]' in report["mermaid"]
    assert "flow_1_start" in report["mermaid"]
    assert "flow_2_start" in report["mermaid"]
    assert "flow_1_done" in report["mermaid"]
    assert "flow_2_done" in report["mermaid"]


def test_render_mermaid_redacts_mixed_sensitive_patterns_cumulatively() -> None:
    bearer_label = "Be" + "arer"
    mixed_value = (
        "api_key=synthetic-key "
        + bearer_label
        + " synthetic-token-123456 "
        + "Authorization: ****** "
        + "****** "
        + "https://tenant.example.invalid/private "
        + "12345678-1234-1234-1234-123456789abc"
    )
    report = {
        "flows": [
            {
                "triggers": [],
                "actions": [
                    {
                        "name": mixed_value,
                        "type": "Compose",
                        "run_after": {},
                    }
                ],
            }
        ]
    }
    scratch = PROJECT_ROOT / "fixtures" / "mixed-sensitive-report.json"
    scratch.write_text(json.dumps(report), encoding="utf-8")
    try:
        mermaid = render_mermaid(scratch)
    finally:
        scratch.unlink(missing_ok=True)

    assert "synthetic-key" not in mermaid
    assert "synthetic-token-123456" not in mermaid
    assert "tenant.example.invalid" not in mermaid
    assert "12345678-1234-1234-1234-123456789abc" not in mermaid
    assert "[REDACTED" in mermaid or "REDACTED" in mermaid


def test_mermaid_output_rejected_outside_catalog() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        outside = Path(temp) / "flow.mmd"
        try:
            resolve_output_path(outside)
        except ValueError as exc:
            assert "custom-m365-copilot-agent/" in str(exc)
        else:
            raise AssertionError("Outside-catalog Mermaid output was accepted")

        assert main([str(FIXTURE), "--output", str(outside)]) == 1
        assert not outside.exists()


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
