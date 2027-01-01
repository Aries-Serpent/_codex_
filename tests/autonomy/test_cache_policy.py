"""Focused cache quota and protected-cleanup tests."""

from __future__ import annotations

from pathlib import Path

from codex.autonomy.cache_policy import CacheTarget, build_cache_report, plan_cleanup


def test_cache_report_enforces_quota_and_preserves_free_disk(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "payload.bin").write_bytes(b"x" * 32)
    target = CacheTarget(
        name="fixture-cache",
        paths=(cache,),
        default_bytes=16,
        heavy_bytes=64,
        cleanup_safe=True,
    )

    report = build_cache_report(
        tmp_path,
        targets=(target,),
        disk_free_bytes=7 * 1024**3,
        disk_total_bytes=32 * 1024**3,
    )

    assert report["resources"]["free_disk_bytes"] == 7 * 1024**3
    assert report["resources"]["heavy_setup_allowed"] is False
    row = report["caches"][0]
    assert row["measured_bytes"] == 32
    assert row["quota_bytes"] == 16
    assert row["over_quota"] is True


def test_cleanup_plan_never_selects_protected_source_or_database(tmp_path: Path) -> None:
    generated = tmp_path / "node_modules"
    model = tmp_path / "models"
    database = tmp_path / "runtime.sqlite"
    generated.mkdir()
    model.mkdir()
    (generated / "index.js").write_text("ok\n", encoding="utf-8")
    (model / "model.gguf").write_bytes(b"model")
    database.write_bytes(b"database")
    targets = (
        CacheTarget("ui-node-modules", (generated,), 0, 32, cleanup_safe=True),
        CacheTarget("models", (model,), 0, 64, cleanup_safe=False, protected=True),
        CacheTarget("database", (database,), 0, 64, cleanup_safe=False, protected=True),
    )

    plan = plan_cleanup(tmp_path, targets)
    selected = {item["name"] for item in plan}

    assert selected == {"ui-node-modules"}
    assert generated.exists()
    assert model.exists()
    assert database.exists()
