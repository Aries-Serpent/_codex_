#!/usr/bin/env python3
"""Build or verify a safe Dynamics 365 investigation checkpoint bundle."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

CATALOG_ROOT = Path(__file__).resolve().parents[3]
MNT_DATA_ROOT = Path("/mnt/data")

FIXED_TIMESTAMP = "1980-01-01T00:00:00Z"
MAX_FILES = 350
MAX_INDIVIDUAL_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024

SOURCE_ONLY_DIRS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
SOURCE_ONLY_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
    ".log",
    ".bak",
    ".swp",
}
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".utf8",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".config",
    ".html",
    ".htm",
}

EMAIL_PATTERN = re.compile(
    r"(?<![\w.+%-])[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+"
    r"(?:\.[A-Za-z0-9-]+)*(?:\.[A-Za-z]{2,})(?![\w.-])",
    re.IGNORECASE,
)
EMAIL_IN_FILENAME_PATTERN = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    re.IGNORECASE,
)
LIVE_URL_PATTERN = re.compile(
    r"(?i)\b(?:https?|wss?)://[^\s<>'\")\]}]+",
)
SSN_PATTERN = re.compile(
    r"(?!000|666|9\d{2})\d{3}-\d{2}-\d{4}",
)
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+1[-.\s]?)?(?:\(?[2-9]\d{2}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"
)
INTERNATIONAL_PHONE_PATTERN = re.compile(r"(?<!\d)\+[1-9]\d{1,2}(?:[ .-]?\(?\d{1,4}\)?){2,4}(?!\d)")
IPV4_PATTERN = re.compile(
    r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}" r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
)
PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"
    r".*?"
    r"-----END (?:[A-Z0-9]+ )?PRIVATE KEY-----",
    re.DOTALL,
)
BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
GITHUB_TOKEN_PATTERN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{36,})\b"
)
AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
MASKED_SECRET_PATTERN = re.compile(r"\*{3,}")
SHA256_PATTERN = re.compile(r"\b[0-9a-fA-F]{64}\b")
XML_CREDENTIAL_PATTERN = re.compile(
    r"<(?P<tag>"
    r"(?:password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer[_-]?token|"
    r"authorization|credential|client[_-]?secret|signing[_-]?key|"
    r"shared[_-]?access[_-]?signature)"
    r")\b[^>]*>.*?</(?P=tag)>",
    re.IGNORECASE | re.DOTALL,
)
XML_CREDENTIAL_ATTRIBUTE_PATTERN = re.compile(
    r"<(?:password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer[_-]?token|"
    r"authorization|credential|client[_-]?secret|signing[_-]?key|"
    r"shared[_-]?access[_-]?signature)\b[^<>]*>",
    re.IGNORECASE,
)
HTML_CREDENTIAL_ATTRIBUTE_PATTERN = re.compile(
    r"<[^<>]*\b(?:name|id|type|autocomplete)\s*=\s*[\"']?"
    r"(?:password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bearer[_-]?token|"
    r"authorization|credential|client[_-]?secret|signing[_-]?key|"
    r"shared[_-]?access[_-]?signature)[^<>]*>",
    re.IGNORECASE,
)
STRUCTURED_TAG_PATTERN = re.compile(r"<[^<>]+>", re.DOTALL)
CREDENTIAL_ASSIGNMENT_PATTERN = re.compile(r"""(?ix)
    (?<![a-z0-9_-])
    (?P<name>
        "[^"\r\n]+" |
        '[^'\r\n]*' |
        [a-z][a-z0-9_-]*
    )
    \s*(?:[:=])\s*
    (?P<value>
        "[^"\r\n]*" |
        '[^'\r\n]*' |
        [^\r\n,;|&\)\]\}]*?
        (?=
            \s+[a-z][a-z0-9_-]*\s*(?:[:=]) |
            [,\;|&\)\]\}] |
            $
        )
    )
    """)


class CheckpointError(ValueError):
    """Raised when a checkpoint is unsafe or internally inconsistent."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve_signing_key(
    signing_key: str | bytes | None,
    signing_key_file: str | Path | None,
) -> bytes | None:
    raw = signing_key
    if raw is None and signing_key_file is not None:
        key_path = require_bounded_path(signing_key_file, field="Signing-key file")
        if not key_path.is_file():
            raise CheckpointError(f"Signing-key file not found: {key_path}")
        raw = key_path.read_bytes()
    if raw is None:
        return None
    if isinstance(raw, str):
        key = raw.encode("utf-8")
    elif isinstance(raw, bytes):
        key = raw
    else:
        key = b""
    if len(key) < 32:
        raise CheckpointError("Signing key must be at least 32 bytes; provide --signing-key-file")
    return key


def authenticity_signature(
    manifest: dict[str, Any],
    ledger_sha256: str,
    signing_key: bytes | None,
) -> str:
    scope = {str(key): value for key, value in manifest.items() if str(key) != "authenticity"}
    scope["ledger_sha256"] = ledger_sha256
    canonical = json.dumps(
        scope,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    if signing_key is None:
        return sha256_bytes(canonical)
    return hmac.new(signing_key, canonical, hashlib.sha256).hexdigest()


def safe_relative_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise CheckpointError(f"Unsafe checkpoint entry name: {name!r}")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise CheckpointError(f"Absolute checkpoint entry name: {name}")
    posix = PurePosixPath(name)
    if posix.is_absolute() or ".." in posix.parts:
        raise CheckpointError(f"Unsafe checkpoint entry path: {name}")
    if posix.as_posix() != name.rstrip("/"):
        raise CheckpointError(f"Non-canonical checkpoint entry name: {name}")
    return posix


def normalize_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


FORBIDDEN_CONTROL_FIELDS = {
    "liveactions",
    "liveaction",
    "apiplugins",
    "mcpservers",
    "mcpserver",
    "deployment",
    "deployments",
    "deploymentauthorized",
    "tenantmutation",
    "mutatetenant",
    "mutate",
    "productionproof",
    "workflowdispatch",
    "externalendpoint",
    "externalendpoints",
    "livedataverse",
    "livequery",
    "networkcalls",
}


def is_secret_key(key: object) -> bool:
    compact = normalize_key(key)
    markers = (
        "password",
        "passwd",
        "secret",
        "apikey",
        "privatekey",
        "accesstoken",
        "refreshtoken",
        "bearertoken",
        "oauth",
        "authorization",
        "credential",
        "authtoken",
        "authheader",
        "clientsecret",
        "clienttoken",
        "accountkey",
        "connectionkey",
        "sharedsecret",
        "secretkey",
        "subscriptionkey",
        "consumerkey",
        "signingkey",
        "encryptionkey",
        "symmetrickey",
        "sharedaccesssignature",
        "sharedaccesskey",
        "signature",
        "token",
        "trackingtoken",
    )
    generic_key_names = {
        "key",
        "generickey",
        "clientkey",
        "masterkey",
        "databasekey",
        "storagekey",
        "servicekey",
        "sessionkey",
        "hmac",
    }
    false_positive = {
        "assignment",
        "assignee",
        "design",
        "designation",
        "tokenization",
        "secretary",
        "secretariat",
        "sas",
        "sig",
        "sasl",
    }
    if compact in false_positive:
        return False
    if compact in generic_key_names:
        return True
    return (
        compact in markers
        or any(compact.endswith(marker) for marker in markers)
        or compact.startswith(markers)
    )


def sanitize_text(value: str) -> str:
    value = XML_CREDENTIAL_PATTERN.sub("[REDACTED]", value)
    value = XML_CREDENTIAL_ATTRIBUTE_PATTERN.sub("[REDACTED]", value)
    value = HTML_CREDENTIAL_ATTRIBUTE_PATTERN.sub("[REDACTED]", value)

    def replace_structured_tag(match: re.Match[str]) -> str:
        tag = match.group(0)
        name_match = re.match(r"<\s*/?\s*([A-Za-z][A-Za-z0-9:_-]*)", tag)
        tag_name = name_match.group(1) if name_match else ""
        if is_secret_key(tag_name):
            return "[REDACTED]"
        for attribute_match in re.finditer(
            r"(?:name|id|type|autocomplete|class)\s*=\s*[\"']([^\"']+)[\"']",
            tag,
            re.IGNORECASE,
        ):
            if is_secret_key(attribute_match.group(1)):
                return "[REDACTED]"
        for attribute_match in re.finditer(
            r"([A-Za-z][A-Za-z0-9_-]*)\s*=\s*[\"'][^\"']*[\"']",
            tag,
            re.IGNORECASE,
        ):
            if is_secret_key(attribute_match.group(1)):
                return "[REDACTED]"
        return tag

    value = STRUCTURED_TAG_PATTERN.sub(replace_structured_tag, value)
    value = PRIVATE_KEY_PATTERN.sub("[REDACTED]", value)
    value = BEARER_PATTERN.sub("[REDACTED]", value)
    value = JWT_PATTERN.sub("[REDACTED]", value)
    value = GITHUB_TOKEN_PATTERN.sub("[REDACTED]", value)
    value = AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", value)
    value = MASKED_SECRET_PATTERN.sub("[REDACTED]", value)
    value = EMAIL_PATTERN.sub("[REDACTED]", value)
    value = EMAIL_IN_FILENAME_PATTERN.sub("[REDACTED]", value)
    value = PHONE_PATTERN.sub("[REDACTED]", value)
    value = INTERNATIONAL_PHONE_PATTERN.sub("[REDACTED]", value)
    value = IPV4_PATTERN.sub("[REDACTED]", value)
    value = SSN_PATTERN.sub("[REDACTED_SSN]", value)
    value = LIVE_URL_PATTERN.sub("[REDACTED_URL]", value)

    def replace_assignment(match: re.Match[str]) -> str:
        if is_secret_key(match.group("name").strip("\"'")):
            return "[REDACTED]"
        return match.group(0)

    return CREDENTIAL_ASSIGNMENT_PATTERN.sub(replace_assignment, value)


def sanitize_object(value: object) -> object:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, child in value.items():
            redacted_key = sanitize_text(str(key))
            if normalize_key(redacted_key) in FORBIDDEN_CONTROL_FIELDS:
                continue
            compact_key = normalize_key(redacted_key)
            if compact_key in {
                "ledgersha256",
                "ledgerhash",
                "sha256",
                "file_hashes",
                "filehashes",
            }:
                if compact_key in {"file_hashes", "filehashes", "sha256"} and isinstance(
                    child, dict
                ):
                    result[redacted_key] = {
                        str(hash_name): (
                            str(hash_value).lower()
                            if isinstance(hash_value, str)
                            and SHA256_PATTERN.fullmatch(str(hash_value).strip())
                            else "[REDACTED]"
                        )
                        for hash_name, hash_value in child.items()
                    }
                elif isinstance(child, str) and SHA256_PATTERN.fullmatch(child.strip()):
                    result[redacted_key] = child.strip().lower()
                elif isinstance(child, list):
                    result[redacted_key] = [
                        (
                            item.strip().lower()
                            if isinstance(item, str) and SHA256_PATTERN.fullmatch(item.strip())
                            else "[REDACTED]"
                        )
                        for item in child
                    ]
                else:
                    result[redacted_key] = "[REDACTED]"
                continue
            if compact_key in {"signature", "authenticity"}:
                if isinstance(child, str) and SHA256_PATTERN.fullmatch(child.strip()):
                    result[redacted_key] = child.strip().lower()
                elif isinstance(child, dict):
                    result[redacted_key] = sanitize_object(child)
                else:
                    result[redacted_key] = "[REDACTED]"
                continue
            if is_secret_key(redacted_key):
                result[redacted_key] = "[REDACTED]"
            else:
                result[redacted_key] = sanitize_object(child)
        return result
    if isinstance(value, list):
        return [sanitize_object(child) for child in value]
    if isinstance(value, str):
        return sanitize_text(value)
    return value


def sanitize_filename(name: str) -> str:
    sanitized = sanitize_text(name)
    sanitized = re.sub(r"[^A-Za-z0-9._/ -]", "_", sanitized)
    return sanitized.strip("/") or "UNNAMED_PAYLOAD"


def sanitize_payload(name: str, data: bytes) -> bytes:
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in {".xml", ".html", ".htm"}:
        raise CheckpointError(f"Structured XML/HTML checkpoint payload is prohibited: {name}")
    if suffix not in TEXT_SUFFIXES:
        raise CheckpointError(f"Binary or unsupported checkpoint payload is prohibited: {name}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CheckpointError(f"Checkpoint text payload must be UTF-8: {name}") from exc
    if suffix == ".json":
        stripped = text.strip()
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return sanitize_text(text).encode("utf-8")
        sanitized = sanitize_object(parsed)
        return json.dumps(
            sanitized,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    return sanitize_text(text).encode("utf-8")


def load_evidence_register(source: Path) -> dict[str, Any]:
    register_path = source / "evidence_register.json"
    if not register_path.is_file():
        raise CheckpointError("source is missing evidence_register.json")
    try:
        register = json.loads(register_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CheckpointError(f"Invalid evidence_register.json: {exc}") from exc
    if not isinstance(register, dict):
        raise CheckpointError("evidence_register.json must contain a JSON object")
    return register


def inactive_claim_records(register: dict[str, Any]) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for collection_name in (
        "claims",
        "observations",
        "findings",
        "hypotheses",
    ):
        collection = register.get(collection_name, [])
        if not isinstance(collection, list):
            continue
        for item in collection:
            if not isinstance(item, dict):
                continue
            state = str(
                item.get("state") or item.get("evidence_state") or item.get("status") or ""
            ).upper()
            if state not in {"SUPERSEDED", "CONTRADICTED"}:
                continue
            claim_id = str(
                item.get("claim_id") or item.get("id") or item.get("finding_id") or ""
            ).strip()
            claim = (
                item.get("text")
                or item.get("claim")
                or item.get("finding")
                or item.get("hypothesis")
            )
            claim_text = str(claim).strip() if claim is not None else ""
            if claim_id or claim_text:
                records.append(
                    {
                        "claim_id": claim_id,
                        "claim": claim_text,
                        "state": state,
                    }
                )
    return sorted(records, key=lambda record: (record["claim_id"], record["claim"]))


def validate_revision_consistency(
    register: dict[str, Any],
    markdown_payloads: Iterable[tuple[str, bytes]],
) -> None:
    inactive = inactive_claim_records(register)
    if not inactive:
        return

    def normalize_claim(value: str) -> str:
        return re.sub(r"[^a-z0-9]", "", value.casefold())

    for name, data in markdown_payloads:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CheckpointError(f"Deliverable Markdown must be UTF-8: {name}") from exc
        active_sections: list[str] = []
        current_section: list[str] = []
        section_is_active = True
        for line in text.splitlines():
            heading = re.match(r"(?m)^#{1,3}\s+(.+?)\s*$", line)
            if heading:
                if current_section:
                    if section_is_active:
                        active_sections.append("\n".join(current_section))
                    current_section = []
                heading_text = heading.group(1).upper()
                section_is_active = not any(
                    marker in heading_text
                    for marker in (
                        "SUPERSEDED",
                        "CONTRADICTED",
                        "REVISION",
                        "CHANGE HISTORY",
                    )
                )
            current_section.append(line)
        if current_section and section_is_active:
            active_sections.append("\n".join(current_section))

        active_text = "\n".join(active_sections)
        normalized_active = normalize_claim(active_text)
        for record in inactive:
            claim_id = record["claim_id"].strip()
            claim_text = record["claim"].strip()
            found = bool(claim_id and claim_id.casefold() in active_text.casefold()) or bool(
                claim_text and normalize_claim(claim_text) in normalized_active
            )
            if not found:
                continue
            raise CheckpointError(
                "Revision consistency failed: "
                f"{name} lists inactive claim as active: "
                f"{claim_id or claim_text}"
            )


def require_bounded_path(raw: str | Path, *, field: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    resolved = path.resolve()
    allowed_roots = (CATALOG_ROOT.resolve(), MNT_DATA_ROOT.resolve())
    for allowed in allowed_roots:
        try:
            resolved.relative_to(allowed)
            return resolved
        except ValueError:
            continue
    raise CheckpointError(f"{field} must resolve beneath the M365 catalog or /mnt/data: {resolved}")


def collect_payload(source: Path, output: Path) -> dict[str, bytes]:
    payload: dict[str, bytes] = {}
    total = 0
    checkpoint_count = 0
    rca_count = 0
    guide_count = 0
    requester_count = 0
    internal_count = 0

    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise CheckpointError(
                f"Symlinks are prohibited in checkpoint payload: "
                f"{path.relative_to(source).as_posix()}"
            )
        relative = path.relative_to(source)
        if any(part in SOURCE_ONLY_DIRS for part in relative.parts):
            continue
        if relative.parts and relative.parts[0] == ".state":
            continue
        if relative.suffix.lower() in SOURCE_ONLY_SUFFIXES:
            continue
        try:
            if path.resolve() == output.resolve():
                continue
        except OSError:
            # Resolution can fail for an unavailable or broken path.
            # Fall back to absolute normalized paths and reject if resolution
            # failure cannot be handled safely.
            try:
                if path.absolute() == output.absolute():
                    continue
            except OSError as fallback_exc:
                raise CheckpointError(
                    f"Cannot resolve checkpoint payload path: " f"{relative.as_posix()}"
                ) from fallback_exc

        name = sanitize_filename(safe_relative_name(relative.as_posix()).as_posix())
        data = path.read_bytes()
        if len(data) > MAX_INDIVIDUAL_BYTES:
            raise CheckpointError(f"Checkpoint payload exceeds 25 MB: {name}")
        data = sanitize_payload(name, data)
        if len(data) > MAX_INDIVIDUAL_BYTES:
            raise CheckpointError(f"Sanitized checkpoint payload exceeds 25 MB: {name}")
        if name in payload:
            raise CheckpointError(f"Duplicate checkpoint payload entry: {name}")
        payload[name] = data
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise CheckpointError("Checkpoint payload exceeds 128 MB")
        if relative.name.startswith("Checkpoint_") and relative.suffix.lower() == ".md":
            checkpoint_count += 1
        if re.fullmatch(r"RCA_.+_v\d+\.md", relative.name):
            rca_count += 1
        if re.fullmatch(r"Guide_.+_v\d+\.md", relative.name):
            guide_count += 1
        if re.fullmatch(r"Requester_Response_.+\.md", relative.name):
            requester_count += 1
        if re.fullmatch(r"Internal_Tech_Note_.+\.md", relative.name):
            internal_count += 1

    if len(payload) > MAX_FILES:
        raise CheckpointError("Checkpoint payload exceeds 350 files")
    if "evidence_register.json" not in payload:
        raise CheckpointError("Checkpoint source is missing evidence_register.json")
    if checkpoint_count != 1:
        raise CheckpointError(
            "Checkpoint source must contain exactly one Checkpoint_<IncidentID>_vN.md"
        )
    missing_deliverables = [
        name
        for name, count in (
            ("Technical RCA", rca_count),
            ("Continuation or Closeout Guide", guide_count),
            ("Requester Response", requester_count),
            ("Internal Technical Note", internal_count),
        )
        if count != 1
    ]
    if missing_deliverables:
        raise CheckpointError(
            "Checkpoint source is missing exactly-one deliverables: "
            + ", ".join(missing_deliverables)
        )
    return payload


def file_role(name: str) -> str:
    upper = name.upper()
    if name == "evidence_register.json":
        return "evidence_register"
    if name.startswith("RCA_") and name.lower().endswith(".md"):
        return "technical_rca"
    if name.startswith("Guide_") and name.lower().endswith(".md"):
        return "continuation_or_closeout_guide"
    if name.startswith("Requester_Response_") and name.lower().endswith(".md"):
        return "requester_response"
    if name.startswith("Internal_Tech_Note_") and name.lower().endswith(".md"):
        return "internal_technical_note"
    if name.startswith("Checkpoint_") and name.lower().endswith(".md"):
        return "checkpoint"
    if upper.endswith(".CSV") or upper.endswith(".JSON"):
        return "evidence_artifact"
    return "artifact"


def load_existing_state(source: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    packet_path = source / ".state" / "session_startup_packet.json"
    ledger_path = source / ".state" / "ledger.jsonl"
    if not packet_path.exists() and not ledger_path.exists():
        return None, []
    if not packet_path.is_file() or not ledger_path.is_file():
        raise CheckpointError(
            "Checkpoint source state reuse requires both "
            ".state/session_startup_packet.json and .state/ledger.jsonl"
        )
    try:
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError(f"Invalid existing state packet: {exc}") from exc
    if not isinstance(packet, dict):
        raise CheckpointError("Existing state packet must be a JSON object")
    try:
        ledger_text = ledger_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise CheckpointError(f"Existing state ledger must be UTF-8: {exc}") from exc
    ledger_entries: list[dict[str, Any]] = []
    for line_number, line in enumerate(ledger_text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CheckpointError(
                f"Invalid existing state ledger JSONL line {line_number}: {exc}"
            ) from exc
        if not isinstance(entry, dict):
            raise CheckpointError(f"Existing state ledger line {line_number} must be a JSON object")
        sanitized_entry = sanitize_object(entry)
        if not isinstance(sanitized_entry, dict):
            raise CheckpointError(
                f"Existing state ledger line {line_number} must remain a JSON object"
            )
        ledger_entries.append(sanitized_entry)
    return packet, ledger_entries


def build_archive(
    source: Path,
    output: Path,
    incident_id: str,
    version: int,
    objective: str,
    *,
    allow_overwrite: bool = False,
    signing_key: str | bytes | None = None,
    signing_key_file: str | Path | None = None,
) -> dict[str, Any]:
    if isinstance(version, bool) or version < 1:
        raise CheckpointError("Checkpoint version must be a positive integer")
    source = require_bounded_path(source, field="Checkpoint source")
    output = require_bounded_path(output, field="Checkpoint output")
    if output.exists() and not allow_overwrite:
        raise CheckpointError(
            f"Checkpoint output already exists: {output}; "
            "use --force-overwrite only after explicit confirmation"
        )
    resolved_signing_key = resolve_signing_key(signing_key, signing_key_file)
    if not source.is_dir():
        raise CheckpointError("Checkpoint source must be a directory")
    try:
        output.relative_to(source)
    except ValueError:
        output_boundary_separate = True
    else:
        output_boundary_separate = False
    if not output_boundary_separate:
        raise CheckpointError("Checkpoint output must not resolve inside the source directory")
    register = load_evidence_register(source)
    resolved_incident = sanitize_text(
        incident_id or str(register.get("incident_id") or "UNASSIGNED")
    )
    resolved_objective = sanitize_text(
        objective or str(register.get("objective") or "Dynamics 365 evidence investigation")
    )
    payload = collect_payload(source, output)

    markdown_payloads = [
        (name, data)
        for name, data in payload.items()
        if PurePosixPath(name).suffix.lower() == ".md"
    ]
    validate_revision_consistency(register, markdown_payloads)

    file_hashes = {name: sha256_bytes(payload[name]) for name in sorted(payload)}
    standalone_manifest = {
        "schema": "m365.d365-sha256-manifest.v1",
        "incident_id": resolved_incident,
        "version": version,
        "files": dict(sorted(file_hashes.items())),
    }
    standalone_bytes = (
        json.dumps(
            standalone_manifest,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
        + b"\n"
    )
    if "sha256-manifest.json" in payload:
        raise CheckpointError("Source already contains sha256-manifest.json")
    payload["sha256-manifest.json"] = standalone_bytes
    file_hashes["sha256-manifest.json"] = sha256_bytes(standalone_bytes)
    file_hashes = dict(sorted(file_hashes.items()))

    file_roles = {name: file_role(name) for name in sorted(file_hashes)}
    completed = register.get("completed_queries", [])
    if not isinstance(completed, list):
        completed = []
    pending = register.get("remaining_actions", [])
    if not isinstance(pending, list):
        pending = register.get("pending_queue", [])
    if not isinstance(pending, list):
        pending = []
    completed = [sanitize_text(str(step)) for step in completed]
    pending = [sanitize_text(str(step)) for step in pending]

    existing_packet, ledger_entries = load_existing_state(source)

    if existing_packet:
        existing_completed = existing_packet.get("completed_steps")
        if isinstance(existing_completed, list):
            completed = list(
                dict.fromkeys([*(str(step) for step in existing_completed), *completed])
            )
        existing_pending = existing_packet.get("pending_queue")
        if isinstance(existing_pending, list):
            pending = list(dict.fromkeys([*(str(step) for step in existing_pending), *pending]))

    ledger_entry = sanitize_object(
        {
            "event": "d365_checkpoint_export",
            "timestamp": FIXED_TIMESTAMP,
            "iteration": version,
            "details": {
                "incident_id": resolved_incident,
                "objective": resolved_objective,
            },
        }
    )
    if not isinstance(ledger_entry, dict):
        raise CheckpointError("Sanitized checkpoint ledger entry must remain an object")
    ledger_entries.append(ledger_entry)
    ledger_bytes = b"".join(
        json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        + b"\n"
        for entry in ledger_entries
    )
    ledger_hash = sha256_bytes(ledger_bytes)

    state_manifest_data: dict[str, Any] = dict(existing_packet or {})
    state_manifest_data.update(
        {
            "schema_version": (
                int(existing_packet.get("schema_version", 1))
                if existing_packet and isinstance(existing_packet.get("schema_version"), int)
                else 1
            ),
            "created_at": (
                str(existing_packet.get("created_at")).strip()
                if existing_packet and existing_packet.get("created_at")
                else FIXED_TIMESTAMP
            ),
            "incident_id": resolved_incident,
            "iteration": version,
            "objective": resolved_objective,
            "completed_steps": completed,
            "pending_queue": pending,
            "file_roles": file_roles,
            "file_hashes": file_hashes,
            "sha256": file_hashes,
            "ledger": ".state/ledger.jsonl",
            "ledger_sha256": ledger_hash,
        }
    )
    existing_constraints = (
        existing_packet.get("constraints")
        if existing_packet and isinstance(existing_packet.get("constraints"), dict)
        else None
    )
    state_manifest_data["constraints"] = (
        existing_constraints
        if existing_constraints is not None
        else {
            "checkpoint_seconds": 220,
            "network": False,
            "package_install": False,
            "execute_untrusted_archives": False,
            "bootstrap_execution": "none",
        }
    )

    state_manifest = sanitize_object(state_manifest_data)
    if not isinstance(state_manifest, dict):
        raise CheckpointError("Sanitized checkpoint state manifest must remain an object")
    authenticity_scheme = "hmac-sha256" if resolved_signing_key is not None else "sha256-integrity"
    state_manifest["authenticity"] = {
        "scheme": authenticity_scheme,
        "scope": "m365-state-bundle-v1",
        "signature": authenticity_signature(
            state_manifest,
            ledger_hash,
            resolved_signing_key,
        ),
    }
    state_bytes = (
        json.dumps(
            state_manifest,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
        + b"\n"
    )

    entries: dict[str, bytes] = dict(payload)
    entries[".state/session_startup_packet.json"] = state_bytes
    entries[".state/ledger.jsonl"] = ledger_bytes
    if len(entries) > MAX_FILES:
        raise CheckpointError("Checkpoint archive exceeds 350 entries")

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b""
        for name in sorted(entries):
            safe_relative_name(name)
            data = entries[name]
            if len(data) > MAX_INDIVIDUAL_BYTES:
                raise CheckpointError(f"Checkpoint archive entry exceeds 25 MB: {name}")
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o100644) << 16
            archive.writestr(info, data)

    if output.stat().st_size > MAX_ARCHIVE_BYTES:
        raise CheckpointError("Checkpoint archive exceeds 128 MB")
    try:
        verification = verify_archive(
            output,
            signing_key=resolved_signing_key,
            signing_key_file=signing_key_file,
        )
    except (CheckpointError, OSError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        try:
            output.unlink(missing_ok=True)
        except OSError:
            # Cleanup is best-effort and must not replace the original build/verification error.
            pass
        raise exc
    if not verification.get("ok"):
        try:
            output.unlink(missing_ok=True)
        except OSError:
            # Cleanup failure must not mask the failed verification result.
            pass
        raise CheckpointError("Checkpoint build verification failed")
    return {
        "ok": True,
        "output": str(output.resolve()),
        "incident_id": resolved_incident,
        "version": version,
        "entries": len(entries),
        "size": output.stat().st_size,
        "sha256": sha256_file(output),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_safe_archive(bundle: Path) -> dict[str, bytes]:
    if not bundle.is_file():
        raise CheckpointError(f"Checkpoint archive not found: {bundle}")
    if bundle.stat().st_size > MAX_ARCHIVE_BYTES:
        raise CheckpointError("Checkpoint archive exceeds 128 MB")

    entries: dict[str, bytes] = {}
    names: set[str] = set()
    total = 0
    with zipfile.ZipFile(bundle, "r") as archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES:
            raise CheckpointError("Checkpoint archive exceeds 350 entries")
        for info in infos:
            name = info.filename
            if info.is_dir():
                raise CheckpointError(
                    f"Directory entries are prohibited in checkpoint archives: {name}"
                )
            posix = safe_relative_name(name)
            normalized = posix.as_posix()
            if normalized.startswith(".state/") and normalized not in {
                ".state/session_startup_packet.json",
                ".state/ledger.jsonl",
            }:
                raise CheckpointError(f"Undeclared checkpoint state entry is prohibited: {name}")
            if normalized in names:
                raise CheckpointError(f"Duplicate checkpoint archive entry: {normalized}")
            names.add(normalized)
            if info.flag_bits & 0x1:
                raise CheckpointError(f"Encrypted checkpoint entries are prohibited: {name}")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise CheckpointError(f"Symbolic-link checkpoint entries are prohibited: {name}")
            if mode and stat.S_ISCHR(mode):
                raise CheckpointError(f"Character-device checkpoint entries are prohibited: {name}")
            if mode and stat.S_ISBLK(mode):
                raise CheckpointError(f"Block-device checkpoint entries are prohibited: {name}")
            if mode and stat.S_ISFIFO(mode):
                raise CheckpointError(f"FIFO checkpoint entries are prohibited: {name}")
            if any(part in SOURCE_ONLY_DIRS for part in posix.parts):
                raise CheckpointError(f"Source-only archive entry is prohibited: {name}")
            if posix.suffix.lower() in SOURCE_ONLY_SUFFIXES:
                raise CheckpointError(
                    f"Temporary or source-only archive entry is prohibited: {name}"
                )
            if posix.suffix.lower() not in TEXT_SUFFIXES:
                raise CheckpointError(
                    f"Binary or unsupported checkpoint archive entry is prohibited: {name}"
                )
            if info.file_size > MAX_INDIVIDUAL_BYTES:
                raise CheckpointError(f"Checkpoint archive entry exceeds 25 MB: {name}")
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise CheckpointError("Checkpoint archive exceeds 128 MB")
            try:
                data = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                raise CheckpointError(f"Cannot safely read checkpoint entry {name}: {exc}") from exc
            entries[normalized] = data
        bad_member = archive.testzip()
        if bad_member:
            raise CheckpointError(f"Checkpoint CRC check failed for entry: {bad_member}")
    return entries


def verify_archive(
    bundle: Path,
    signing_key: str | bytes | None = None,
    signing_key_file: str | Path | None = None,
) -> dict[str, Any]:
    entries = read_safe_archive(bundle)
    manifest_data = entries.get(".state/session_startup_packet.json")
    ledger_data = entries.get(".state/ledger.jsonl")
    if manifest_data is None:
        raise CheckpointError("Checkpoint archive is missing .state/session_startup_packet.json")
    if ledger_data is None:
        raise CheckpointError("Checkpoint archive is missing .state/ledger.jsonl")

    try:
        manifest = json.loads(manifest_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError(f"Invalid checkpoint state manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise CheckpointError("Checkpoint state manifest must be a JSON object")
    for required in (
        "iteration",
        "incident_id",
        "objective",
        "completed_steps",
        "pending_queue",
        "file_roles",
        "file_hashes",
        "ledger_sha256",
        "constraints",
        "authenticity",
    ):
        if required not in manifest:
            raise CheckpointError(
                f"Checkpoint state manifest is missing required field: {required}"
            )
    constraints = manifest["constraints"]
    if not isinstance(constraints, dict):
        raise CheckpointError("Checkpoint manifest constraints must be an object")
    required_constraints = {
        "checkpoint_seconds",
        "network",
        "package_install",
        "execute_untrusted_archives",
        "bootstrap_execution",
    }
    missing_constraints = sorted(required_constraints - set(constraints))
    extra_constraints = sorted(set(constraints) - required_constraints)
    if missing_constraints:
        raise CheckpointError(
            "Checkpoint manifest missing required constraints: " + ", ".join(missing_constraints)
        )
    if extra_constraints:
        raise CheckpointError(
            "Checkpoint manifest has undeclared constraints: " + ", ".join(extra_constraints)
        )
    checkpoint_seconds = constraints["checkpoint_seconds"]
    if (
        isinstance(checkpoint_seconds, bool)
        or not isinstance(checkpoint_seconds, int)
        or not 0 <= checkpoint_seconds <= 220
    ):
        raise CheckpointError(
            "Checkpoint manifest checkpoint_seconds must be an integer between 0 and 220"
        )
    for key in ("network", "package_install", "execute_untrusted_archives"):
        if constraints[key] is not False:
            raise CheckpointError(f"Checkpoint manifest constraint must be false: {key}")
    if constraints["bootstrap_execution"] != "none":
        raise CheckpointError("Checkpoint manifest bootstrap_execution must be exactly 'none'")
    hashes = manifest["file_hashes"]
    roles = manifest["file_roles"]
    if not isinstance(hashes, dict) or not isinstance(roles, dict):
        raise CheckpointError("Checkpoint manifest hashes and roles must be JSON objects")

    payload_names = sorted(name for name in entries if not name.startswith(".state/"))
    if set(payload_names) != set(hashes):
        raise CheckpointError("Checkpoint manifest payload names do not match archive entries")
    if set(payload_names) != set(roles):
        raise CheckpointError("Checkpoint manifest file roles do not match archive entries")
    required_roles = {
        "technical_rca",
        "continuation_or_closeout_guide",
        "requester_response",
        "internal_technical_note",
        "checkpoint",
        "evidence_register",
    }
    missing_roles = sorted(required_roles - set(roles.values()))
    if missing_roles:
        raise CheckpointError(
            "Checkpoint archive is missing deliverable roles: " + ", ".join(missing_roles)
        )
    for name in payload_names:
        digest = str(hashes[name]).strip().lower()
        if len(digest) != 64:
            raise CheckpointError(f"Invalid SHA-256 for checkpoint payload: {name}")
        if sha256_bytes(entries[name]) != digest:
            raise CheckpointError(f"SHA-256 mismatch for checkpoint payload: {name}")

    ledger_hash = manifest["ledger_sha256"]
    if not isinstance(ledger_hash, str) or sha256_bytes(ledger_data) != ledger_hash:
        raise CheckpointError("Checkpoint ledger SHA-256 mismatch")
    try:
        ledger_text = ledger_data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CheckpointError("Checkpoint ledger must be UTF-8") from exc
    ledger_entries: list[dict[str, Any]] = []
    for line_number, line in enumerate(ledger_text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CheckpointError(
                f"Invalid checkpoint ledger JSONL line {line_number}: {exc}"
            ) from exc
        if not isinstance(entry, dict):
            raise CheckpointError(f"Checkpoint ledger line {line_number} must be a JSON object")
        if not str(entry.get("event") or "").strip():
            raise CheckpointError(f"Checkpoint ledger line {line_number} is missing event")
        if not str(entry.get("timestamp") or "").strip():
            raise CheckpointError(f"Checkpoint ledger line {line_number} is missing timestamp")
        ledger_entries.append(entry)
    if not ledger_entries:
        raise CheckpointError("Checkpoint ledger must contain at least one entry")

    authenticity = manifest["authenticity"]
    if not isinstance(authenticity, dict):
        raise CheckpointError("Checkpoint authenticity metadata must be an object")
    scheme = authenticity.get("scheme")
    if scheme not in {"hmac-sha256", "sha256-integrity"}:
        raise CheckpointError(
            "Checkpoint authenticity scheme must be hmac-sha256 or sha256-integrity"
        )
    if authenticity.get("scope") != "m365-state-bundle-v1":
        raise CheckpointError("Checkpoint authenticity scope mismatch")
    signature = authenticity.get("signature")
    if not isinstance(signature, str) or len(signature) != 64:
        raise CheckpointError("Checkpoint authenticity signature is invalid")
    try:
        int(signature, 16)
    except ValueError as exc:
        raise CheckpointError("Checkpoint authenticity signature is invalid") from exc
    resolved_signing_key = resolve_signing_key(signing_key, signing_key_file)
    if scheme == "hmac-sha256" and resolved_signing_key is None:
        raise CheckpointError(
            "HMAC-signed checkpoint requires an approved signing key "
            "from an allowed signing-key file"
        )
    expected_signature = authenticity_signature(
        manifest,
        str(ledger_hash).strip().lower(),
        resolved_signing_key if scheme == "hmac-sha256" else None,
    )
    if not hmac.compare_digest(signature.lower(), expected_signature):
        raise CheckpointError("Checkpoint authenticity signature mismatch")

    standalone = entries.get("sha256-manifest.json")
    if standalone is None:
        raise CheckpointError("Checkpoint archive is missing sha256-manifest.json")
    try:
        sha_manifest = json.loads(standalone.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError(f"Invalid sha256-manifest.json: {exc}") from exc
    if not isinstance(sha_manifest, dict) or not isinstance(sha_manifest.get("files"), dict):
        raise CheckpointError("SHA-256 manifest must contain a files object")
    standalone_hashes = sha_manifest["files"]
    expected_payload_hashes = {
        name: str(hashes[name]) for name in payload_names if name != "sha256-manifest.json"
    }
    if standalone_hashes != expected_payload_hashes:
        raise CheckpointError("Standalone SHA-256 manifest does not match checkpoint payloads")

    evidence_data = entries.get("evidence_register.json")
    if evidence_data is None:
        raise CheckpointError("Checkpoint archive is missing evidence_register.json")
    try:
        register = json.loads(evidence_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError(f"Invalid checkpoint evidence register: {exc}") from exc
    if not isinstance(register, dict):
        raise CheckpointError("Checkpoint evidence register must be a JSON object")

    evidence_incident = str(register.get("incident_id") or "UNASSIGNED").strip()
    manifest_incident = str(manifest.get("incident_id") or "UNASSIGNED").strip()
    if evidence_incident in {"", "UNASSIGNED"}:
        raise CheckpointError("Checkpoint evidence register has no resolved incident_id")
    if manifest_incident != evidence_incident:
        raise CheckpointError("Checkpoint incident_id does not match evidence register")
    if str(sha_manifest.get("incident_id") or "UNASSIGNED").strip() != evidence_incident:
        raise CheckpointError("Standalone SHA-256 manifest incident_id mismatch")
    if manifest.get("iteration") != sha_manifest.get("version"):
        raise CheckpointError("Checkpoint manifest/version mismatch")

    checkpoint_names = [
        name for name in payload_names if re.fullmatch(r"Checkpoint_.+_v\d+\.md", name)
    ]
    if len(checkpoint_names) != 1:
        raise CheckpointError("Checkpoint archive must contain exactly one checkpoint document")
    checkpoint_match = re.fullmatch(r"Checkpoint_(.+)_v(\d+)\.md", checkpoint_names[0])
    if checkpoint_match is None:
        raise CheckpointError("Checkpoint document name is invalid")
    checkpoint_incident = checkpoint_match.group(1)
    checkpoint_version = int(checkpoint_match.group(2))
    if checkpoint_incident != evidence_incident:
        raise CheckpointError("Checkpoint filename incident_id mismatch")
    if checkpoint_version != manifest.get("iteration"):
        raise CheckpointError("Checkpoint filename version mismatch")
    markdown_payloads = [
        (name, data)
        for name, data in entries.items()
        if PurePosixPath(name).suffix.lower() == ".md"
    ]
    validate_revision_consistency(register, markdown_payloads)

    return {
        "ok": True,
        "bundle": str(bundle.resolve()),
        "manifest": manifest,
        "files": payload_names,
        "sha256": sha256_file(bundle),
    }


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="Build a checkpoint archive")
    build.add_argument("--source", required=True)
    build.add_argument("--output", required=True)
    build.add_argument("--incident-id", default="")
    build.add_argument("--version", type=int, default=1)
    build.add_argument("--objective", default="")
    build.add_argument(
        "--force-overwrite",
        "--confirm-overwrite",
        "--allow-overwrite",
        dest="allow_overwrite",
        action="store_true",
        help="Explicitly permit overwriting an existing checkpoint",
    )
    build.add_argument(
        "--signing-key-file",
        help="Path to an explicit HMAC signing key file (at least 32 bytes)",
    )
    build.add_argument("--json", action="store_true")

    verify = subparsers.add_parser("verify", help="Verify a checkpoint archive")
    verify.add_argument("--bundle", required=True)
    verify.add_argument(
        "--signing-key-file",
        help="Path to an explicit HMAC signing key file (at least 32 bytes)",
    )
    verify.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            source = Path(args.source)
            if not source.is_dir():
                raise CheckpointError(f"Checkpoint source not found: {source}")
            result = build_archive(
                source,
                Path(args.output),
                args.incident_id,
                args.version,
                args.objective,
                allow_overwrite=args.allow_overwrite,
                signing_key_file=args.signing_key_file,
            )
        else:
            result = verify_archive(
                Path(args.bundle),
                signing_key_file=args.signing_key_file,
            )
        if args.json:
            sys.stdout.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
        else:
            if args.command == "build":
                print(
                    f"Built checkpoint bundle: {result['output']} " f"({result['entries']} entries)"
                )
            else:
                print(f"Verified checkpoint bundle: {result['bundle']}")
        return 0
    except (CheckpointError, OSError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
