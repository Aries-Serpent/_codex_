import sys

import pytest

from scripts.security_patterns import secret_detector_template


def test_directory_scan_with_no_secrets_exits_zero(tmp_path, monkeypatch):
    target = tmp_path / "clean"
    target.mkdir()
    (target / "clean.txt").write_text("nothing to report\n", encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["secret_detector_template.py", str(target)])
    with pytest.raises(SystemExit) as exc:
        secret_detector_template.main()

    assert exc.value.code == 0


def test_directory_scan_with_secret_exits_one(tmp_path, monkeypatch, capsys):
    target = tmp_path / "findings"
    target.mkdir()
    (target / "secret.txt").write_text(
        'api_key = "' + ('a' * 32) + '"\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(sys, "argv", ["secret_detector_template.py", str(target)])
    with pytest.raises(SystemExit) as exc:
        secret_detector_template.main()

    assert exc.value.code == 1
    assert "redacted" in capsys.readouterr().out
