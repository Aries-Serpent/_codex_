from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import cast

import pytest

CATALOG_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CATALOG_ROOT))

os.environ.setdefault(
    "M365_STATE_SIGNING_KEY",
    "test-only-m365-state-signing-key-32-bytes",
)

from tools.state_bundle import (  # noqa: E402
    LEDGER_NAME,
    MANIFEST_NAME,
    StateBundleError,
    append_ledger_entry,
    export_state_bundle,
    read_ledger,
    read_safe_state_zip,
    rehydrate_state_bundle,
    verify_state_bundle,
)


def test_state_bundle_security_boundaries_and_authenticity() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bundle = root / "secure.zip"
        export_state_bundle(
            {
                "jane.doe@example.com_123-45-6789.txt": (
                    b"https://tenant.example.test/private "
                    b"123-45-6789 key=plaintextsecret "
                    b'{"live_actions":[{"execute":"mutate"}],'
                    b'"mcp_servers":["https://example.invalid"],'
                    b'"deployment_authorized":true,"safe":"retained"}'
                )
            },
            bundle,
            "Security boundary",
        )
        with zipfile.ZipFile(bundle, "r") as archive:
            dumped = b"\n".join(
                archive.read(info.filename) for info in archive.infolist() if not info.is_dir()
            )
            names = archive.namelist()
        assert "jane.doe@example.com" not in "\n".join(names)
        assert "123-45-6789" not in "\n".join(names)
        assert b"tenant.example.test" not in dumped
        assert b"123-45-6789" not in dumped
        assert b"plaintextsecret" not in dumped
        assert b"live_actions" not in dumped
        assert b"mcp_servers" not in dumped
        assert b"deployment_authorized" not in dumped

        with pytest.raises(StateBundleError, match="already exists"):
            export_state_bundle(
                {"payload.txt": b"second"},
                bundle,
                "Overwrite guard",
            )

        wrong_key = b"wrong-only-m365-state-signing-key-32"
        with pytest.raises(StateBundleError, match="authenticity signature mismatch"):
            verify_state_bundle(bundle, signing_key=wrong_key)

        with pytest.raises(StateBundleError, match="Binary or unsupported"):
            export_state_bundle(
                {"payload.bin": b"https://tenant.example.test/key=plaintextsecret"},
                root / "binary.zip",
                "Binary guard",
            )

        with pytest.raises(StateBundleError, match="network"):
            export_state_bundle(
                {"payload.txt": b"safe"},
                root / "unsafe-constraints.zip",
                "Unsafe constraints",
                constraints={"network": True},
            )


def test_mapping_export_redacts_pii_and_secret_shaped_payload() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bundle = root / "mapping.zip"
        export_state_bundle(
            {
                "payload.txt": (
                    b"Contact alice@example.com 555-123-4567 192.168.1.20 "
                    b"****** Authorization: ******"
                )
            },
            bundle,
            "PII alice@example.com",
            completed_steps=["contact alice@example.com"],
            ledger_entries=[{"event": "pii", "detail": "******"}],
        )

        with zipfile.ZipFile(bundle, "r") as archive:
            dumped = b"\n".join(
                archive.read(info.filename) for info in archive.infolist() if not info.is_dir()
            )

        assert b"alice@example.com" not in dumped
        assert b"555-123-4567" not in dumped
        assert b"192.168.1.20" not in dumped
        assert b"hunter2" not in dumped
        assert b"supersecret" not in dumped
        assert b"compound-secret" not in dumped
        assert b"[REDACTED]" in dumped


def test_authorization_object_and_utf16_payload_remain_safe_and_structured() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        utf16_payload = (
            "Contact alice@example.com and use +44 20 7946 0018 " "AccountKey=BASE64SECRET"
        ).encode("utf-16")
        bundle = root / "authorization.zip"
        export_state_bundle(
            {
                "authorization.json": json.dumps(
                    {
                        "authorization": {
                            "mode": "read-only",
                            "operator_context": "analyst",
                        }
                    }
                ).encode("utf-8"),
                "utf16.txt": utf16_payload,
            },
            bundle,
            "Authorization context",
        )
        with zipfile.ZipFile(bundle, "r") as archive:
            authorization = json.loads(archive.read("authorization.json").decode("utf-8"))
            utf16 = archive.read("utf16.txt")
        assert authorization["authorization"]["mode"] == "read-only"
        assert authorization["authorization"]["operator_context"] == "analyst"
        utf16_text = utf16.decode("utf-16")
        assert "alice@example.com" not in utf16_text
        assert "+44 20 7946 0018" not in utf16_text
        assert "BASE64SECRET" not in utf16_text


def test_mapping_and_ledger_redact_complete_pem_blocks() -> None:
    pem = "-----BEGIN PRIVATE KEY-----\n" "synthetic-private-key-body\n" "-----END PRIVATE KEY-----"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bundle = root / "pem.zip"
        export_state_bundle(
            {"payload.txt": pem.encode("utf-8")},
            bundle,
            "Private key gate",
        )
        with zipfile.ZipFile(bundle, "r") as archive:
            dumped = b"\n".join(
                archive.read(info.filename) for info in archive.infolist() if not info.is_dir()
            )
        assert b"BEGIN PRIVATE KEY" not in dumped
        assert b"synthetic-private-key-body" not in dumped
        assert b"END PRIVATE KEY" not in dumped

        ledger = root / "ledger.jsonl"
        append_ledger_entry(
            ledger,
            "private-key",
            {"detail": pem},
        )
        ledger_text = ledger.read_text(encoding="utf-8")
        assert "BEGIN PRIVATE KEY" not in ledger_text
        assert "synthetic-private-key-body" not in ledger_text
        assert "END PRIVATE KEY" not in ledger_text


def test_directory_export_redacts_pii_and_secret_shaped_payload() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text(
            "Email bob@example.com from 555-123-4567 via 10.0.0.8 " "api_key=directorysecret",
            encoding="utf-8",
        )
        bundle = root / "directory.zip"
        export_state_bundle(source, bundle, "Directory PII gate")

        with zipfile.ZipFile(bundle, "r") as archive:
            dumped = b"\n".join(
                archive.read(info.filename) for info in archive.infolist() if not info.is_dir()
            )

        assert b"bob@example.com" not in dumped
        assert b"555-123-4567" not in dumped
        assert b"10.0.0.8" not in dumped
        assert b"directorysecret" not in dumped
        assert b"[REDACTED]" in dumped


def test_export_verify_rehydrate_round_trip() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "input.txt").write_text("standalone-state", encoding="utf-8")
        (source / "nested").mkdir()
        (source / "nested" / "artifact.json").write_text(
            '{"ok": true}\n',
            encoding="utf-8",
        )
        output = root / "state.zip"

        result = export_state_bundle(
            source,
            output,
            "Synthetic checkpoint",
            completed_steps=["capture input"],
            pending_queue=["generate report"],
            file_roles={"input.txt": "input", "nested/artifact.json": "artifact"},
        )
        verification = verify_state_bundle(output)

        assert result["entries"] == 4
        assert verification["ok"] is True
        manifest = cast(dict[str, object], verification["manifest"])
        files = cast(list[str], verification["files"])
        assert manifest["iteration"] == 1
        assert manifest["objective"] == "Synthetic checkpoint"
        assert manifest["completed_steps"] == ["capture input"]
        assert manifest["pending_queue"] == ["generate report"]
        assert set(files) == {"input.txt", "nested/artifact.json"}
        assert LEDGER_NAME in zipfile.ZipFile(output).namelist()
        assert MANIFEST_NAME in zipfile.ZipFile(output).namelist()

        destination = root / "rehydrated"
        rehydrated = rehydrate_state_bundle(output, destination)
        assert rehydrated["executed_payload"] is False
        assert (destination / "input.txt").read_text(encoding="utf-8") == ("standalone-state")
        assert json.loads(
            (destination / "nested" / "artifact.json").read_text(encoding="utf-8")
        ) == {"ok": True}
        assert (destination / MANIFEST_NAME).is_file()
        assert (destination / LEDGER_NAME).is_file()


def test_rehydrate_reads_archive_once_and_reuses_verified_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("verified-original", encoding="utf-8")
        bundle = root / "state.zip"
        export_state_bundle(source, bundle, "One-read rehydration")

        real_read = read_safe_state_zip
        calls = 0

        def counted_read(path: str | Path) -> dict[str, bytes]:
            nonlocal calls
            calls += 1
            entries = real_read(path)
            with zipfile.ZipFile(Path(path), "a") as archive:
                archive.comment = b"mutated-after-read"
            return entries

        monkeypatch.setattr(
            "tools.state_bundle.read_safe_state_zip",
            counted_read,
        )
        destination = root / "rehydrated"
        rehydrated = rehydrate_state_bundle(bundle, destination)

        assert calls == 1
        assert rehydrated["executed_payload"] is False
        assert (destination / "payload.txt").read_text(encoding="utf-8") == ("verified-original")


def test_negative_checkpoint_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("payload", encoding="utf-8")
        with pytest.raises(StateBundleError, match="checkpoint_seconds"):
            export_state_bundle(
                source,
                root / "negative.zip",
                "Negative checkpoint",
                constraints={"checkpoint_seconds": -1},
            )


def test_export_is_deterministic_and_fixed_metadata() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_bytes(b"payload")
        first = root / "first.zip"
        second = root / "second.zip"
        export_state_bundle(source, first, "Deterministic")
        export_state_bundle(source, second, "Deterministic")

        assert first.read_bytes() == second.read_bytes()
        with zipfile.ZipFile(first) as archive:
            assert archive.comment == b""
            for info in archive.infolist():
                assert info.date_time == (1980, 1, 1, 0, 0, 0)
                assert not stat.S_ISLNK(info.external_attr >> 16)


def test_ledger_append_and_existing_source_ledger() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        state_dir = source / ".state"
        state_dir.mkdir(parents=True)
        ledger = state_dir / "ledger.jsonl"
        ledger.write_text(
            '{"event":"existing","timestamp":"1980-01-01T00:00:00Z"}\n',
            encoding="utf-8",
        )
        original = ledger.read_bytes()
        appended = append_ledger_entry(
            ledger,
            "checkpoint",
            {"step": "verified", "email": "alice@example.com"},
            iteration=2,
            timestamp="1980-01-01T00:00:00Z",
        )
        assert appended["event"] == "checkpoint"
        assert appended["details"]["email"] == "[REDACTED]"
        entries = read_ledger(ledger)
        assert [entry["event"] for entry in entries] == ["existing", "checkpoint"]

        (source / "payload.txt").write_text("payload", encoding="utf-8")
        output = root / "state.zip"
        export_state_bundle(source, output, "Ledger round trip")

        assert ledger.read_bytes() == original + (
            b'{"details":{"email":"[REDACTED]","step":"verified"},"event":"checkpoint",'
            b'"iteration":2,"timestamp":"1980-01-01T00:00:00Z"}\n'
        )
        verification = verify_state_bundle(output)
        ledger_entries = cast(list[dict[str, object]], verification["ledger"])
        assert any(entry["event"] == "existing" for entry in ledger_entries)


def test_missing_ledger_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("payload", encoding="utf-8")
        bundle = root / "bundle.zip"
        export_state_bundle(source, bundle, "Missing ledger")

        without_ledger = root / "without-ledger.zip"
        with zipfile.ZipFile(bundle, "r") as original_archive:
            staged = {
                info.filename: original_archive.read(info)
                for info in original_archive.infolist()
                if not info.is_dir() and info.filename != LEDGER_NAME
            }
        with zipfile.ZipFile(without_ledger, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(staged.items()):
                archive.writestr(name, data)
        with pytest.raises(StateBundleError, match="ledger.jsonl"):
            verify_state_bundle(without_ledger)


def test_payload_hash_mismatch_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("original", encoding="utf-8")
        bundle = root / "bundle.zip"
        export_state_bundle(source, bundle, "Integrity")

        tampered = root / "tampered.zip"
        with zipfile.ZipFile(bundle, "r") as original_archive:
            staged = {
                info.filename: (
                    b"tampered" if info.filename == "payload.txt" else original_archive.read(info)
                )
                for info in original_archive.infolist()
                if not info.is_dir()
            }
        with zipfile.ZipFile(tampered, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(staged.items()):
                archive.writestr(name, data)

        with pytest.raises(StateBundleError, match="SHA-256 mismatch"):
            verify_state_bundle(tampered)


def test_crc_corruption_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bundle = root / "crc.zip"
        with zipfile.ZipFile(
            bundle,
            "w",
            compression=zipfile.ZIP_STORED,
        ) as archive:
            archive.writestr("payload.txt", b"original")

        with zipfile.ZipFile(bundle, "r") as archive:
            info = archive.getinfo("payload.txt")
            data_offset = info.header_offset
        raw = bytearray(bundle.read_bytes())
        name_length = int.from_bytes(raw[data_offset + 26 : data_offset + 28], "little")
        extra_length = int.from_bytes(raw[data_offset + 28 : data_offset + 30], "little")
        payload_offset = data_offset + 30 + name_length + extra_length
        raw[payload_offset] ^= 0xFF
        bundle.write_bytes(raw)

        with pytest.raises(StateBundleError, match="CRC"):
            verify_state_bundle(bundle)


def test_traversal_duplicate_symlink_and_encryption_are_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)

        traversal = root / "traversal.zip"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../escape.txt", b"escape")
        with pytest.raises(StateBundleError, match="Unsafe"):
            verify_state_bundle(traversal)

        duplicate = root / "duplicate.zip"
        with zipfile.ZipFile(duplicate, "w") as archive:
            archive.writestr("payload.txt", b"one")
            archive.writestr("payload.txt", b"two")
        with pytest.raises(StateBundleError, match="Duplicate"):
            verify_state_bundle(duplicate)

        symlink = root / "symlink.zip"
        with zipfile.ZipFile(symlink, "w") as archive:
            info = zipfile.ZipInfo("link")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "target")
        with pytest.raises(StateBundleError, match="Symbolic-link"):
            verify_state_bundle(symlink)

        encrypted = root / "encrypted.zip"
        with zipfile.ZipFile(encrypted, "w") as archive:
            info = zipfile.ZipInfo(MANIFEST_NAME)
            archive.writestr(info, b"{}")
        raw = bytearray(encrypted.read_bytes())
        local = raw.find(b"PK\x03\x04")
        central = raw.find(b"PK\x01\x02")
        if local >= 0:
            raw[local + 6 : local + 8] = (1).to_bytes(2, "little")
        if central >= 0:
            raw[central + 8 : central + 10] = (1).to_bytes(2, "little")
        encrypted.write_bytes(raw)
        with pytest.raises(StateBundleError, match="Encrypted"):
            verify_state_bundle(encrypted)


def test_rehydrate_rejects_destination_symlink() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("payload", encoding="utf-8")
        bundle = root / "state.zip"
        export_state_bundle(source, bundle, "Symlink destination")

        outside = root / "outside"
        outside.mkdir()
        destination = root / "destination"
        destination.symlink_to(outside, target_is_directory=True)

        with pytest.raises(StateBundleError, match="symbolic link"):
            rehydrate_state_bundle(bundle, destination)


def test_source_only_mapping_and_extra_state_entry_are_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with pytest.raises(StateBundleError, match="[Ss]ource-only"):
            export_state_bundle(
                {".git/config": b"source-control"},
                root / "source-only.zip",
                "Reject source metadata",
            )

        with pytest.raises(StateBundleError, match="[Ss]ource-only"):
            export_state_bundle(
                {"cache.tmp": b"temporary"},
                root / "temporary.zip",
                "Reject cache",
            )

        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("payload", encoding="utf-8")
        bundle = root / "state.zip"
        export_state_bundle(source, bundle, "Extra state")

        tampered = root / "extra-state.zip"
        with zipfile.ZipFile(bundle, "r") as original:
            staged = {
                info.filename: original.read(info)
                for info in original.infolist()
                if not info.is_dir()
            }
        staged[".state/extra.json"] = b"{}"
        with zipfile.ZipFile(tampered, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(staged.items()):
                archive.writestr(name, data)

        with pytest.raises(StateBundleError, match="Unexpected state-control"):
            verify_state_bundle(tampered)


def test_state_payload_rejects_xml_credentials_and_invalid_utf8() -> None:
    with tempfile.TemporaryDirectory(dir=CATALOG_ROOT) as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "xml.xml").write_text(
            "<password>synthetic-password</password>",
            encoding="utf-8",
        )
        bundle = root / "state.zip"
        with pytest.raises(StateBundleError, match="XML/HTML"):
            export_state_bundle(source, bundle, "Reject XML payload")

        invalid = root / "invalid"
        invalid.mkdir()
        (invalid / "payload.txt").write_bytes(b"bad-\xff-data")
        with pytest.raises(StateBundleError, match="UTF-8"):
            export_state_bundle(invalid, root / "invalid.zip", "Reject invalid UTF-8")


def test_state_structured_xml_html_and_role_metadata_are_rejected_or_redacted() -> None:
    with tempfile.TemporaryDirectory(dir=CATALOG_ROOT) as temp:
        root = Path(temp)

        for filename, payload in (
            ("credential.xml", '<password value="supersecret"/>'),
            ("credential.html", '<input name="password" value="supersecret">'),
        ):
            source = root / ("source_" + filename.replace(".", "_"))
            source.mkdir()
            (source / filename).write_text(payload, encoding="utf-8")
            with pytest.raises(StateBundleError, match="XML/HTML"):
                export_state_bundle(source, root / f"{filename}.zip", "Reject structured markup")

        plain_source = root / "plain"
        plain_source.mkdir()
        (plain_source / "payload.txt").write_text(
            '<password value="supersecret"/>\n'
            '<input name="password" value="supersecret">\n'
            '<input name="account_password" value="compound-secret">',
            encoding="utf-8",
        )
        plain_bundle = root / "plain.zip"
        export_state_bundle(plain_source, plain_bundle, "Redact structured markup")
        with zipfile.ZipFile(plain_bundle, "r") as archive:
            dumped = b"\n".join(
                archive.read(info.filename) for info in archive.infolist() if not info.is_dir()
            )
        assert b"supersecret" not in dumped
        assert b"<password" not in dumped
        assert b"<input" not in dumped

        role_source = root / "role"
        role_source.mkdir()
        (role_source / "payload.txt").write_text("payload", encoding="utf-8")
        with pytest.raises(StateBundleError, match="PII or secret-shaped"):
            export_state_bundle(
                role_source,
                root / "role-secret.zip",
                "Reject secret role",
                file_roles={"payload.txt": "api_key=synthetic-secret"},
            )


def test_state_hmac_covers_resume_control_fields() -> None:
    with tempfile.TemporaryDirectory(dir=CATALOG_ROOT) as temp:
        root = Path(temp)
        source = root / "source"
        source.mkdir()
        (source / "payload.txt").write_text("safe payload", encoding="utf-8")
        bundle = root / "state.zip"
        export_state_bundle(
            source,
            bundle,
            "Resume control",
            completed_steps=["completed"],
            pending_queue=["pending"],
        )

        staged: dict[str, bytes] = {}
        with zipfile.ZipFile(bundle, "r") as archive:
            staged = {
                info.filename: archive.read(info.filename)
                for info in archive.infolist()
                if not info.is_dir()
            }
        manifest = json.loads(staged[MANIFEST_NAME].decode("utf-8"))
        manifest["pending_queue"] = ["tampered"]
        manifest["created_at"] = "2026-12-12T00:00:00Z"
        manifest["incident_id"] = "tampered-incident"
        staged[MANIFEST_NAME] = json.dumps(manifest, sort_keys=True).encode("utf-8")

        tampered = root / "tampered.zip"
        with zipfile.ZipFile(tampered, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(staged.items()):
                archive.writestr(name, data)

        with pytest.raises(StateBundleError, match="authenticity signature mismatch"):
            verify_state_bundle(tampered)
