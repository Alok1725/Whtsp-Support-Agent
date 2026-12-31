"""Backups without a database: encryption, file names, and what gets deleted."""

from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet

from scripts import backup, restore

pytestmark = [pytest.mark.unit, pytest.mark.security]

NOW = datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
DUMP = b"PGDMP a private message"


@pytest.fixture(autouse=True)
def key(monkeypatch) -> str:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("BACKUP_KEY", key)
    monkeypatch.setattr(backup, "in_database", lambda *_, **__: DUMP)
    return key


def make_old(folder, age: timedelta):
    path = folder / backup.file_name(NOW - age)
    path.write_bytes(b"old")
    return path


def test_the_file_is_encrypted_and_can_be_read_again(tmp_path) -> None:
    path = backup.run(tmp_path / "new", now=NOW)
    assert path.name == "support-20270120-120000.dump.enc"
    assert b"private" not in path.read_bytes()
    assert restore.decrypt(path) == DUMP
    assert [item.name for item in path.parent.iterdir()] == [path.name]  # No unencrypted leftover.


def test_only_our_own_expired_backups_are_deleted(tmp_path) -> None:
    expired = make_old(tmp_path, backup.KEEP + timedelta(seconds=1))
    recent = make_old(tmp_path, backup.KEEP - timedelta(seconds=1))
    foreign = [tmp_path / "before-7.1.dump", tmp_path / "support-x.dump.enc", tmp_path / "copy-support-20200101-000000.dump.enc"]
    for path in foreign:
        path.write_bytes(b"not ours")
    new = backup.run(tmp_path, now=NOW)
    assert not expired.exists()
    assert all(path.exists() for path in (recent, new, *foreign))


@pytest.mark.parametrize("dump", [b"", b"error: no such database"])
def test_a_failed_dump_saves_and_deletes_nothing(tmp_path, monkeypatch, dump: bytes) -> None:
    expired = make_old(tmp_path, timedelta(days=100))
    monkeypatch.setattr(backup, "in_database", lambda *_, **__: dump)
    with pytest.raises(SystemExit):
        backup.run(tmp_path, now=NOW)
    assert list(tmp_path.iterdir()) == [expired]


@pytest.mark.parametrize("value", [None, "", "too-short"])
def test_without_a_proper_key_nothing_is_saved(tmp_path, monkeypatch, value, capsys) -> None:
    # Set to an empty value rather than removed: the real .env has a key.
    monkeypatch.setenv("BACKUP_KEY", value or "")
    with pytest.raises(SystemExit, match="BACKUP_KEY") as error:
        backup.run(tmp_path, now=NOW)
    assert not value or value not in str(error.value)
    assert list(tmp_path.iterdir()) == []


def test_a_wrong_key_or_a_damaged_file_is_refused(tmp_path, monkeypatch) -> None:
    path = backup.run(tmp_path, now=NOW)
    good = path.read_bytes()
    path.write_bytes(good[:100] + bytes([good[100] ^ 1]) + good[101:])
    with pytest.raises(SystemExit, match="damaged"):
        restore.decrypt(path)
    path.write_bytes(good)
    monkeypatch.setenv("BACKUP_KEY", Fernet.generate_key().decode())
    with pytest.raises(SystemExit, match="key"):
        restore.decrypt(path)


def test_the_newest_backup_is_taken(tmp_path) -> None:
    make_old(tmp_path, timedelta(days=2))
    newest = make_old(tmp_path, timedelta(days=1))
    (tmp_path / "zzz.dump").write_bytes(b"")
    assert restore.newest(tmp_path) == newest
    with pytest.raises(SystemExit, match="No backup"):
        restore.newest(tmp_path / "missing")
