"""Compatibility layer for the legacy `codex.cli` import surface."""

from __future__ import annotations

import argparse


class CLI:
    """Very small compatibility CLI wrapper used by legacy tests."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def execute(self, command=None, **kwargs):
        if command is None:
            raise ValueError("command is required")
        return {"status": "ok", "command": str(command)}


def parse_arguments(argv=None):
    if argv is None:
        raise TypeError("argv cannot be None")
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--value", default=None)
    args, _ = parser.parse_known_args(list(argv))
    return args


try:
    from aries_serpent_core.cli import cli
except (ImportError, AttributeError):  # pragma: no cover - optional legacy surface
    cli = None


__all__ = ["CLI", "parse_arguments", "cli"]


def main(argv=None) -> int:
    """Compatibility entry point for the unified autonomous core."""

    from codex.autonomy.cli import codex_main

    return codex_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
