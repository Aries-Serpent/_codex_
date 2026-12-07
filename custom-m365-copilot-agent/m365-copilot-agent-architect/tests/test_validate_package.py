from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.build_package import build_package
from tools.validate_package import validate_source


def temp_root() -> Path:
    root = PROJECT_ROOT / "tests" / ".tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_validate_real_source_directory() -> None:
    result = validate_source(PROJECT_ROOT / "appPackage")
    assert result["ok"], result["findings"]


def test_validate_real_zip() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        output = Path(temp) / "package.zip"
        build_package(PROJECT_ROOT / "appPackage", output)
        result = validate_source(output)
        assert result["ok"], result["findings"]
        with zipfile.ZipFile(output) as archive:
            assert archive.testzip() is None
