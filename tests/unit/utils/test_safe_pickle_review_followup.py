from unittest.mock import patch

import utils.safe_pickle as safe_pickle


def test_plain_pickle_load_does_not_initialize_default_key(tmp_path):
    file_path = tmp_path / "plain.pkl"
    file_path.write_bytes(safe_pickle.trusted_pickle_dumps({"ok": True}))

    with patch("utils.safe_pickle.Path.home", return_value=tmp_path):
        loaded = safe_pickle.safe_pickle_load(
            file_path,
            use_restricted_unpickler=True,
        )

    assert loaded == {"ok": True}
    assert not (tmp_path / ".codex" / "pickle.key").exists()


def test_secret_key_file_is_reused_after_creation(tmp_path):
    with patch("utils.safe_pickle.Path.home", return_value=tmp_path):
        first = safe_pickle._get_secret_key()
        second = safe_pickle._get_secret_key()

    key_file = tmp_path / ".codex" / "pickle.key"
    assert len(first) == 32
    assert second == first
    assert key_file.read_bytes() == first
