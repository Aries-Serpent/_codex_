"""Portable Playwright MCP stdio launcher for Copilot agents."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def resolve_npx() -> Path | None:
    home = Path(os.environ.get("HOME", "")).expanduser()
    candidates = (
        Path(os.environ.get("CODEX_NPX_BIN", "")),
        home / ".local" / "opt" / "codex-node" / "bin" / "npx",
        home / ".local" / "bin" / "npx",
        Path(shutil.which("npx") or ""),
    )
    for candidate in candidates:
        if str(candidate) and candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def resolve_chromium() -> Path | None:
    home = Path(os.environ.get("HOME", "")).expanduser()
    candidates: tuple[Path, ...] = (
        Path(os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", "")),
        Path(os.environ.get("CODEX_CHROMIUM_EXECUTABLE", "")),
        home / ".local" / "bin" / "chromium",
    )
    cache_roots = (
        Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")),
        home / ".cache" / "ms-playwright",
        ROOT / "cognitive_app" / "node_modules" / ".cache" / "ms-playwright",
    )
    cache_candidates: list[Path] = []
    for cache_root in cache_roots:
        if str(cache_root) and cache_root.is_dir():
            cache_candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux64/chrome")))
            cache_candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux/chrome")))
            cache_candidates.extend(
                sorted(
                    cache_root.glob(
                        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"
                    )
                )
            )
    candidates = (
        *candidates,
        *cache_candidates,
        home / ".local" / "portable-root" / "usr" / "bin" / "chromium",
        home / ".local" / "portable-root" / "usr" / "lib" / "chromium" / "chrome",
        Path(shutil.which("chromium") or ""),
        Path(shutil.which("chromium-browser") or ""),
        Path(shutil.which("google-chrome") or ""),
        Path("/usr/bin/chromium"),
        Path("/usr/bin/chromium-browser"),
    )
    for candidate in candidates:
        if not str(candidate) or not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        try:
            candidate = candidate.resolve(strict=True)
        except (FileNotFoundError, RuntimeError):
            continue
        try:
            result = subprocess.run(
                [str(candidate), "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
                env=build_environment(),
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return candidate
    return None


def build_environment() -> dict[str, str]:
    environment = os.environ.copy()
    home = Path(os.environ.get("HOME", "")).expanduser()
    paths = (
        home / ".local" / "portable-root" / "usr" / "lib" / "pulseaudio",
        home / ".local" / "portable-root" / "usr" / "lib",
        home / ".local" / "portable-root" / "lib",
    )
    existing = environment.get("LD_LIBRARY_PATH", "")
    environment["LD_LIBRARY_PATH"] = ":".join(
        value for value in (*(str(path) for path in paths), existing) if value
    )

    for icu_candidate in (
        home / ".local" / "portable-root" / "usr" / "share" / "icu" / "76.1",
        Path("/usr/share/icu"),
    ):
        if icu_candidate.is_dir():
            environment.setdefault("NODE_ICU_DATA", str(icu_candidate))
            break

    environment.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(home / ".cache" / "ms-playwright"))
    return environment


def main() -> int:
    npx = resolve_npx()
    chromium = resolve_chromium()
    if npx is None:
        raise RuntimeError("npx runtime not found")
    if chromium is None:
        raise RuntimeError("Chromium executable not found")

    arguments = [
        str(npx),
        "-y",
        "@playwright/mcp@0.0.40",
        "--headless",
        "--browser",
        "chromium",
        "--executable-path",
        str(chromium),
    ]
    os.chdir(ROOT)
    os.execvpe(str(npx), arguments, build_environment())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
