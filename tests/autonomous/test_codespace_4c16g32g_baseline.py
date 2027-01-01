"""Phase 0 characterization tests for the Codespaces 4/16/32 baseline.

These tests are read-only: they inspect repository configuration and source contracts
without creating containers, changing settings, starting services, or invoking GitHub APIs.
They intentionally describe the target and may fail until the baseline refactor is implemented.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEVCONTAINER = ROOT / ".devcontainer" / "devcontainer.json"


def _load_jsonc(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    result: list[str] = []
    index = 0
    in_string = False
    escape = False

    while index < len(text):
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""

        if in_string:
            result.append(char)
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            index += 1
            continue

        if char == '"':
            in_string = True
            result.append(char)
            index += 1
            continue

        if char == "/" and next_char == "/":
            index += 2
            while index < len(text) and text[index] not in "\r\n":
                index += 1
            continue

        if char == "/" and next_char == "*":
            index += 2
            while index + 1 < len(text) and text[index : index + 2] != "*/":
                index += 1
            index += 2
            continue

        result.append(char)
        index += 1

    return json.loads("".join(result))


def test_host_requirements_describe_4c16g32g_baseline() -> None:
    devcontainer = _load_jsonc(DEVCONTAINER)

    assert devcontainer["hostRequirements"] == {
        "cpus": 4,
        "memory": "16gb",
        "storage": "32gb",
    }


def test_keepalive_is_not_enabled_in_container_defaults() -> None:
    devcontainer = _load_jsonc(DEVCONTAINER)

    container_env = devcontainer["containerEnv"]
    assert container_env.get("CODEX_KEEPALIVE_ENABLED", "false") == "false"


def test_post_attach_has_no_keepalive_activation() -> None:
    post_attach = (ROOT / ".devcontainer" / "scripts" / "post-attach.sh").read_text(
        encoding="utf-8"
    )

    assert "codespace_keepalive.py" not in post_attach


def test_doctor_contract_targets_the_4c16g32g_profile() -> None:
    from codex.autonomy.doctor import doctor_codespace
    from codex.autonomy.profile import CODESPACE_PROFILE, CODESPACE_RESOURCE_POLICY

    report = doctor_codespace(ROOT)

    assert CODESPACE_PROFILE == "github-codespace-4c"
    assert report.profile == CODESPACE_PROFILE
    assert CODESPACE_RESOURCE_POLICY.minimum_cpu_count == 4
    assert CODESPACE_RESOURCE_POLICY.minimum_disk_free_bytes == 8 * 1024**3
    assert CODESPACE_RESOURCE_POLICY.maximum_rss_bytes == 12 * 1024**3
    assert CODESPACE_RESOURCE_POLICY.maximum_normal_storage_bytes == 24 * 1024**3
