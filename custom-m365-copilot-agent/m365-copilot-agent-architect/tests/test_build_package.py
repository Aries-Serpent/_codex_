from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.build_package import BuildError, build_package, resolve_source


def temp_root() -> Path:
    root = PROJECT_ROOT / "tests" / ".tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_package_tools_reject_outside_catalog_paths() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        outside = Path(temp) / "outside-package"
        outside.mkdir()
        (outside / "manifest.json").write_text("{}", encoding="utf-8")
        with pytest.raises(BuildError, match="catalog boundary"):
            resolve_source(outside)

        with pytest.raises(BuildError, match="catalog boundary"):
            build_package(
                PROJECT_ROOT / "appPackage",
                Path(temp) / "outside.zip",
            )


def test_build_package_creates_root_archive() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        output = Path(temp) / "package.zip"
        result = build_package(PROJECT_ROOT / "appPackage", output)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            assert "manifest.json" in names
            assert not any(name.startswith("m365-copilot-agent-architect/") for name in names)
        assert result["entries"] == len(names)
        assert output.stat().st_size > 0


def test_build_package_rejects_rendered_credential_macro() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        source = Path(temp) / "appPackage"
        source.mkdir()
        (source / "manifest.json").write_text(
            '{"description":"${{ config.SECRET }}"}\n',
            encoding="utf-8",
        )
        output = Path(temp) / "secret.zip"
        try:
            build_package(
                source,
                output,
                macros={"config.SECRET": "api_key=abcdefghijklmnop"},
            )
        except BuildError as exc:
            assert "credential-shaped" in str(exc)
        else:
            raise AssertionError("Rendered credential macro was accepted")


def test_build_package_inlines_toolkit_macros() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        source = Path(temp) / "appPackage"
        source.mkdir()
        (source / "manifest.json").write_text(
            '{"version":"${{ config.VERSION }}"}\n',
            encoding="utf-8",
        )
        output = Path(temp) / "macro.zip"
        build_package(
            source,
            output,
            macros={"config.VERSION": "1.19"},
        )
        with zipfile.ZipFile(output) as archive:
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        assert manifest["version"] == "1.19"
