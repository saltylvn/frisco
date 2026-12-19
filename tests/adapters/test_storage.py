import pytest

from frisco.adapters.storage import LocalFolderStorage


def test_put_then_get_round_trips(tmp_path):
    store = LocalFolderStorage(tmp_path)
    store.put("calls/c1.wav", b"RIFF")
    assert store.get("calls/c1.wav") == b"RIFF"


def test_put_overwrites_same_key(tmp_path):
    store = LocalFolderStorage(tmp_path)
    store.put("a.wav", b"one")
    store.put("a.wav", b"two")
    assert store.get("a.wav") == b"two"


def test_get_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        LocalFolderStorage(tmp_path).get("nope.wav")


@pytest.mark.parametrize("key", ["../evil", "/etc/passwd", "a/../../evil", ""])
def test_keys_cannot_escape_root(tmp_path, key):
    with pytest.raises(ValueError):
        LocalFolderStorage(tmp_path).put(key, b"x")


def test_database_url_comes_from_env_and_is_not_echoed(monkeypatch):
    from frisco.adapters.db import MissingDatabaseUrl, database_url

    monkeypatch.delenv("FRISCO_DATABASE_URL", raising=False)
    with pytest.raises(MissingDatabaseUrl) as err:
        database_url()
    assert "postgresql://" not in str(err.value)
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://u:secret@h/d")
    assert database_url() == "postgresql://u:secret@h/d"
