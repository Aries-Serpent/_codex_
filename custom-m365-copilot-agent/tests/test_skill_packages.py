from __future__ import annotations

import stat
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

CATALOG_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CATALOG_ROOT))

from tools.build_skill_packages import (  # noqa: E402
    SkillBuildError,
    build_all_skill_packages,
    build_skill_package,
    validate_skill_source,
    validate_skill_zip,
)


def write_skill_source(
    root: Path,
    *,
    name: str = "sample-skill",
    description: str = "Validates a sample file. Use when asked to inspect a sample.",
) -> Path:
    source = root / name
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(
        f"---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        f"---\n\n"
        f"# Sample skill\n\n"
        f"Inspect the attached file and return a deterministic summary.\n",
        encoding="utf-8",
    )
    (source / "references").mkdir()
    (source / "references" / "matrix.md").write_text(
        "# Matrix\n",
        encoding="utf-8",
    )
    return source


def test_catalog_builds_two_uploadable_skill_packages() -> None:
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "dist" / "skills"
        result = build_all_skill_packages(
            CATALOG_ROOT / "skills",
            output,
        )
        names = {skill["name"] for skill in result["skills"]}
        assert names == {
            "m365-copilot-agent-architect",
            "power-automate-d365-flow-expert",
            "easm-authority-resolver",
            "easm-context-compiler",
            "easm-evaluation-harness",
            "easm-validator",
        }
        for skill in result["skills"]:
            zip_path = Path(skill["output"])
            assert zip_path.is_file()
            validation = validate_skill_zip(zip_path)
            assert validation["ok"] is True
            with zipfile.ZipFile(zip_path, "r") as archive:
                assert archive.testzip() is None
                assert "SKILL.md" in archive.namelist()
                assert (
                    sum(name.rsplit("/", 1)[-1] == "SKILL.md" for name in archive.namelist()) == 1
                )
                assert all(
                    not info.filename.startswith("/") and ".." not in Path(info.filename).parts
                    for info in archive.infolist()
                )


def test_multi_skill_archive_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "multi"
        (source / "one").mkdir(parents=True)
        (source / "two").mkdir()
        (source / "one" / "SKILL.md").write_text(
            "---\nname: first-skill\ndescription: Runs first workflow. Use for first tasks.\n---\n",
            encoding="utf-8",
        )
        (source / "two" / "SKILL.md").write_text(
            "---\nname: second-skill\ndescription: Runs second workflow. Use for second tasks.\n---\n",
            encoding="utf-8",
        )
        with pytest.raises(SkillBuildError, match="exactly one"):
            validate_skill_source(source)


def test_frontmatter_name_and_description_limits() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bad_name = write_skill_source(root, name="Bad--Name")
        with pytest.raises(SkillBuildError, match="name"):
            validate_skill_source(bad_name)

        quoted = write_skill_source(
            root,
            name="quoted-description",
            description='"Quoted description. Use for quoted tasks."',
        )
        with pytest.raises(SkillBuildError, match="unquoted"):
            validate_skill_source(quoted)


def test_bom_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = write_skill_source(root)
        skill = source / "SKILL.md"
        skill.write_bytes(b"\xef\xbb\xbf" + skill.read_bytes())
        with pytest.raises(SkillBuildError, match="BOM"):
            validate_skill_source(source)


def test_script_network_and_package_fetch_are_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = write_skill_source(root)
        scripts = source / "scripts"
        scripts.mkdir()
        (scripts / "unsafe.py").write_text(
            "import requests\nrequests.get('https://example.invalid')\n",
            encoding="utf-8",
        )
        with pytest.raises(SkillBuildError, match="network"):
            validate_skill_source(source)


def test_zip_traversal_duplicate_symlink_and_encryption_are_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)

        traversal = root / "traversal.zip"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../escape.txt", b"escape")
        with pytest.raises(SkillBuildError, match="Unsafe"):
            validate_skill_zip(traversal)

        duplicate = root / "duplicate.zip"
        with zipfile.ZipFile(duplicate, "w") as archive:
            archive.writestr("SKILL.md", b"one")
            archive.writestr("SKILL.md", b"two")
        with pytest.raises(SkillBuildError, match="Duplicate"):
            validate_skill_zip(duplicate)

        symlink = root / "symlink.zip"
        with zipfile.ZipFile(symlink, "w") as archive:
            info = zipfile.ZipInfo("link.txt")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "target")
        with pytest.raises(SkillBuildError, match="Symbolic-link"):
            validate_skill_zip(symlink)


def test_zip_encryption_and_crc_corruption_are_rejected() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)

        encrypted = root / "encrypted.zip"
        with zipfile.ZipFile(encrypted, "w") as archive:
            archive.writestr("SKILL.md", b"encrypted")
        raw = bytearray(encrypted.read_bytes())
        local = raw.find(b"PK\x03\x04")
        central = raw.find(b"PK\x01\x02")
        if local >= 0:
            raw[local + 6 : local + 8] = (1).to_bytes(2, "little")
        if central >= 0:
            raw[central + 8 : central + 10] = (1).to_bytes(2, "little")
        encrypted.write_bytes(raw)
        with pytest.raises(SkillBuildError, match="Encrypted"):
            validate_skill_zip(encrypted)

        crc = root / "crc.zip"
        with zipfile.ZipFile(
            crc,
            "w",
            compression=zipfile.ZIP_STORED,
        ) as archive:
            archive.writestr("payload.txt", b"original")
        with zipfile.ZipFile(crc, "r") as archive:
            info = archive.getinfo("payload.txt")
            header_offset = info.header_offset
        raw = bytearray(crc.read_bytes())
        name_length = int.from_bytes(
            raw[header_offset + 26 : header_offset + 28],
            "little",
        )
        extra_length = int.from_bytes(
            raw[header_offset + 28 : header_offset + 30],
            "little",
        )
        payload_offset = header_offset + 30 + name_length + extra_length
        raw[payload_offset] ^= 0xFF
        crc.write_bytes(raw)
        with pytest.raises(SkillBuildError, match="CRC"):
            validate_skill_zip(crc)


def test_deterministic_skill_zip_metadata() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = write_skill_source(root)
        first = root / "first.zip"
        second = root / "second.zip"
        build_skill_package(source, first)
        build_skill_package(source, second)

        assert first.read_bytes() == second.read_bytes()
        with zipfile.ZipFile(first, "r") as archive:
            assert archive.comment == b""
            for info in archive.infolist():
                assert info.date_time == (1980, 1, 1, 0, 0, 0)
                assert not stat.S_ISLNK(info.external_attr >> 16)
