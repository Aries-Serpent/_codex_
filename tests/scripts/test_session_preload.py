"""Tests for the Copilot session preload script."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from scripts.ci import startup_health


def test_session_preload_output_is_bounded(tmp_path) -> None:
    """The preload output should remain stable and truncated."""
    repo_root = Path(__file__).parent.parent.parent
    script_path = repo_root / ".github" / "scripts" / "session_preload.py"
    packet_path = tmp_path / "session_startup_packet.json"
    packet = json.loads((repo_root / ".codex" / "session_startup_packet.json").read_text())
    observed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for target in (packet.get("authority"), packet.get("session_context", {}).get("authority")):
        if isinstance(target, dict):
            target["observed_at"] = observed_at
            target["freshness_ttl_seconds"] = 300
            target["freshness"] = "fresh"
    packet["generated_at"] = observed_at
    packet["session_context_fingerprint"] = startup_health._capability_fingerprint(
        packet["session_context"]
    )
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    env = os.environ.copy()
    env["SESSION_STARTUP_PACKET_PATH"] = str(packet_path)
    result = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        cwd=repo_root,
        env=env,
        timeout=120,
        check=False,
    )

    assert result.returncode == 0, "Result must not be empty"
    assert "::group::✅ AGENTIC REPO STATE" in result.stdout, "Result must not be empty"
    assert "::endgroup::" in result.stdout, "Result must not be empty"
    assert len(result.stdout) < 30_000, "Collection must not be empty"
    assert "Historical snapshot; not current GitHub settings" in result.stdout
    assert "::group::✅ AGENTIC REPO STATE — Auth is PERMANENTLY ACTIVE" not in result.stdout
    assert (
        "Actual GitHub permissions, approvals, and platform settings remain external."
        in result.stdout
    )


def test_session_preload_rejects_unvalidated_authority_packet(tmp_path) -> None:
    repo_root = Path(__file__).parent.parent.parent
    script_path = repo_root / ".github" / "scripts" / "session_preload.py"
    packet_path = tmp_path / "session_startup_packet.json"
    packet = json.loads((repo_root / ".codex" / "session_startup_packet.json").read_text())
    packet["session_context"]["authority"] = None
    packet["authority"] = None
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    env = os.environ.copy()
    env["SESSION_STARTUP_PACKET_PATH"] = str(packet_path)
    result = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        cwd=repo_root,
        env=env,
        timeout=120,
        check=False,
    )

    assert result.returncode != 0
    assert "Session authority packet failed validation" in result.stderr
