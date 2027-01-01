"""Focused tests for Codespace gate resource budgets."""

from __future__ import annotations

from types import SimpleNamespace

from codex.autonomy.verification.resources import GIB, ResourceGuard


class FixedProbe:
    def __init__(self, **values: int | None) -> None:
        self.values = values

    def probe(self) -> SimpleNamespace:
        defaults = {
            "cpu_count": 4,
            "memory_total_bytes": 16 * GIB,
            "memory_available_bytes": 8 * GIB,
            "disk_total_bytes": 32 * GIB,
            "disk_free_bytes": 20 * GIB,
        }
        defaults.update(self.values)
        return SimpleNamespace(**defaults)


def test_resource_guard_reports_process_and_system_rss_separately() -> None:
    guard = ResourceGuard(
        ".",
        probe=FixedProbe(),
        rss_probe=lambda: (int(12.1 * GIB), int(11 * GIB)),
    )

    report = guard.check()

    assert report.process_peak_rss_bytes == int(12.1 * GIB)
    assert report.system_rss_bytes == 11 * GIB
    assert report.allowed is False
    assert any("process peak RSS" in issue for issue in report.issues)


def test_resource_guard_fails_closed_on_unknown_measurements() -> None:
    guard = ResourceGuard(
        ".",
        probe=FixedProbe(cpu_count=None, memory_available_bytes=None),
        rss_probe=lambda: (None, None),
    )

    report = guard.check()

    assert report.allowed is False
    assert any("CPU" in issue for issue in report.issues)
    assert any("available RAM" in issue for issue in report.issues)
    assert any("process peak RSS" in issue for issue in report.issues)
    assert any("system RSS" in issue for issue in report.issues)


def test_resource_guard_warns_below_reserve_and_stops_below_hard_limit() -> None:
    warning = ResourceGuard(
        ".",
        probe=FixedProbe(disk_free_bytes=int(7.5 * GIB)),
        rss_probe=lambda: (1 * GIB, 1 * GIB),
    ).check()
    stopped = ResourceGuard(
        ".",
        probe=FixedProbe(disk_free_bytes=int(5.9 * GIB), memory_available_bytes=int(2.9 * GIB)),
        rss_probe=lambda: (1 * GIB, 1 * GIB),
    ).check()

    assert warning.allowed is True
    assert any("8 GiB reserve" in item for item in warning.warnings)
    assert stopped.allowed is False
    assert any("6 GiB" in issue for issue in stopped.issues)
    assert any("3 GiB" in issue for issue in stopped.issues)
