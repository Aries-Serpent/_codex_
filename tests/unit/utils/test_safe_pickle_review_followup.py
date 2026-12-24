import base64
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


def test_coerce_fernet_key_handles_invalid_or_wrong_length_material():
    invalid = safe_pickle._coerce_fernet_key(b"not-valid-base64-$")
    wrong_length = safe_pickle._coerce_fernet_key(base64.b64encode(b"short"))

    assert len(base64.urlsafe_b64decode(invalid)) == 32
    assert len(base64.urlsafe_b64decode(wrong_length)) == 32


def test_secret_key_file_is_reused_after_creation(tmp_path):
    with patch("utils.safe_pickle.Path.home", return_value=tmp_path):
        first = safe_pickle._get_secret_key()
        second = safe_pickle._get_secret_key()

    key_file = tmp_path / ".codex" / "pickle.key"
    assert len(first) == 32
    assert second == first
    assert key_file.read_bytes() == first
