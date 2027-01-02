"""Executable one-venv wheel and sdist acceptance for the Codespace profile."""

from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(command: list[str], *, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def _single_artifact(directory: Path, suffix: str) -> Path:
    matches = sorted(directory.glob(f"*{suffix}"))
    assert len(matches) == 1, f"expected one {suffix} artifact, found {matches}"
    return matches[0]


def _assert_isolated_install(python: Path, artifacts: Path, artifact: Path) -> None:
    _run([str(python), "-I", "-m", "pip", "install", "--upgrade", "pip"], cwd=artifacts)

    if artifact.suffix == ".gz":
        _run(
            [
                str(python),
                "-I",
                "-m",
                "pip",
                "install",
                "build==1.6.1",
                "setuptools==84.1.0",
                "wheel==0.48.0",
            ],
            cwd=artifacts,
        )
        _run(
            [
                str(python),
                "-I",
                "-m",
                "pip",
                "install",
                "--find-links",
                str(artifacts),
                "--no-build-isolation",
                str(artifact),
            ],
            cwd=artifacts,
        )
    else:
        _run(
            [
                str(python),
                "-I",
                "-m",
                "pip",
                "install",
                "--find-links",
                str(artifacts),
                str(artifact),
            ],
            cwd=artifacts,
        )

    _run(
        [str(python), "-I", "-c", "import codex.autonomy.cli; print('CLI_IMPORT_OK')"],
        cwd=artifacts,
    )
    _run([str(python), "-I", "-m", "pip", "check"], cwd=artifacts)

    freeze = _run([str(python), "-I", "-m", "pip", "freeze"], cwd=artifacts)
    heavy = re.compile(
        r"(?im)^([^\n]*(?:torch|transformers|datasets|accelerate|peft|ray|playwright|maturin|sentence-transformers|faiss)[^\n]*)$"
    )
    assert not heavy.findall(freeze.stdout), freeze.stdout


def test_codespace_builds_and_installs_wheel_and_sdist(tmp_path: Path) -> None:
    artifacts = tmp_path / "codex-ml-dist"
    artifacts.mkdir()

    _run(
        [
            sys.executable,
            "-I",
            "-m",
            "build",
            "--no-isolation",
            "--outdir",
            str(artifacts),
            str(ROOT),
        ],
        cwd=ROOT,
    )
    wheel = _single_artifact(artifacts, ".whl")
    sdist = _single_artifact(artifacts, ".tar.gz")

    _run(
        [
            sys.executable,
            "-I",
            str(ROOT / "scripts/release/publishing_assurance.py"),
            "validate-dist",
            "--distribution",
            "codex-ml",
            "--dist-dir",
            str(artifacts),
        ],
        cwd=ROOT,
    )

    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
    assert "codex/autonomy/cli.py" in names
    assert not any(name.startswith(("torch/", "torch.")) for name in names)

    hatch_venv = tmp_path / "hatch-venv"
    _run([sys.executable, "-m", "venv", str(hatch_venv)], cwd=ROOT)
    hatch_python = hatch_venv / "bin" / "python"
    _run(
        [
            str(hatch_python),
            "-I",
            "-m",
            "pip",
            "install",
            "--upgrade",
            "pip",
        ],
        cwd=ROOT,
    )
    _run(
        [
            str(hatch_python),
            "-I",
            "-m",
            "pip",
            "install",
            "hatchling==1.32.0",
            "build==1.6.1",
            "setuptools==84.1.0",
            "wheel==0.48.0",
        ],
        cwd=ROOT,
    )

    dependencies = tmp_path / "workspace-dependencies"
    dependencies.mkdir()
    for package in ("packages/contracts", "packages/cognitive_sdk"):
        _run(
            [
                str(hatch_python),
                "-I",
                "-m",
                "build",
                "--no-isolation",
                "--outdir",
                str(dependencies),
                str(ROOT / package),
            ],
            cwd=ROOT,
        )

    assert len(list(dependencies.glob("codex_contracts-*.whl"))) == 1
    assert len(list(dependencies.glob("codex_cognitive_sdk-*.whl"))) == 1

    wheel_venv = tmp_path / "wheel-venv"
    _run([sys.executable, "-m", "venv", str(wheel_venv)], cwd=ROOT)
    wheel_python = wheel_venv / "bin" / "python"
    _assert_isolated_install(wheel_python, dependencies, wheel)

    sdist_venv = tmp_path / "sdist-venv"
    _run([sys.executable, "-m", "venv", str(sdist_venv)], cwd=ROOT)
    sdist_python = sdist_venv / "bin" / "python"
    _assert_isolated_install(sdist_python, dependencies, sdist)
