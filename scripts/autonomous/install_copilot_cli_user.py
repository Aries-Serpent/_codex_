"""Install and validate the GitHub Copilot CLI in the user-local prefix."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

VERSION = os.environ.get("CODEX_COPILOT_CLI_VERSION", "1.0.119")
PACKAGE = f"@github/copilot@{VERSION}"


def find_node() -> tuple[Path | None, Path | None, Path | None]:
    home = Path(os.environ.get("HOME", "")).expanduser()
    candidates = (
        home / ".local" / "opt" / "codex-node" / "bin" / "node",
        home / ".local" / "bin" / "node",
        Path(os.environ.get("CODEX_NODE_FEATURE_BIN", "")),
        Path(shutil.which("node") or ""),
    )
    for candidate in candidates:
        if not str(candidate) or not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        try:
            result = subprocess.run(
                [str(candidate), "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        version = result.stdout.strip()
        if result.returncode == 0 and version.startswith(("v22.", "v24.", "v26.")):
            directory = candidate.parent
            npm = directory / "npm"
            npx = directory / "npx"
            if not npm.is_file():
                npm = Path(shutil.which("npm") or "")
            if not npx.is_file():
                npx = Path(shutil.which("npx") or "")
            if npm.is_file() and npx.is_file():
                return candidate, npm, npx
    return None, None, None


def find_icu_data() -> Path | None:
    candidates = (
        Path("/home/vscode/.local/portable-root/usr/share/icu/76.1"),
        Path("/usr/share/icu"),
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def executable_version(executable: Path) -> str | None:
    try:
        result = subprocess.run(
            [str(executable), "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip().splitlines()[0] if result.stdout.strip() else None


def main() -> int:
    home = Path(os.environ.get("HOME", "")).expanduser()
    local_bin = home / ".local" / "bin"
    prefix = home / ".local" / "opt" / "codex-copilot"
    target = prefix / "bin" / "copilot"

    existing = executable_version(target)
    installed_match = re.search(
        r"(?<!\d)(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?!\d)", existing or ""
    )
    installed_version = installed_match.group(1) if installed_match else None
    if existing and installed_version == VERSION:
        local_bin.mkdir(parents=True, exist_ok=True)
        link = local_bin / "copilot"
        link.unlink(missing_ok=True)
        link.symlink_to(target)
        print(f"copilot {existing} already installed at {target}")
        return 0

    node, npm, npx = find_node()
    if node is None or npm is None or npx is None:
        raise RuntimeError("supported Node 22+, npm, and npx runtime not found")

    prefix.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["HOME"] = str(home)
    environment["PATH"] = f"{node.parent}:{environment.get('PATH', '')}"

    portable_library = Path("/home/vscode/.local/portable-root/usr/lib")
    portable_lib = Path("/home/vscode/.local/portable-root/lib")
    if portable_library.is_dir():
        existing_library = environment.get("LD_LIBRARY_PATH", "")
        environment["LD_LIBRARY_PATH"] = ":".join(
            value
            for value in (
                str(portable_library),
                str(portable_lib),
                existing_library,
            )
            if value
        )

    icu_data = find_icu_data()
    if icu_data:
        environment["NODE_ICU_DATA"] = str(icu_data)

    result = subprocess.run(
        [str(npm), "install", "--prefix", str(prefix), "--global", PACKAGE],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
        timeout=300,
    )
    if result.returncode != 0:
        raise RuntimeError("Copilot CLI npm installation failed")

    if not target.is_file() and not target.is_symlink():
        raise RuntimeError("Copilot CLI executable was not created")

    local_bin.mkdir(parents=True, exist_ok=True)
    link = local_bin / "copilot"
    link.unlink(missing_ok=True)
    link.symlink_to(target)

    installed = executable_version(target)
    if not installed:
        raise RuntimeError("installed Copilot CLI failed version validation")
    print(f"copilot {installed} installed at {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
