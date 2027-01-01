"""Backups: what comes back is what went in, and a bad one changes nothing."""

import io
import tarfile

import pytest

import finch_engine
from test_server import finch_server  # noqa: F401  Puts server/ on the path.

import backup


@pytest.fixture
def data(tmp_path):
    """A database with tables at two levels, deletes, and a log not yet in a table."""
    folder = tmp_path / "db"
    with finch_engine.Database(folder, sync_every_write=False) as db:
        for n in range(700):
            db.create({"error": f"bug{n}", "notes": f"{n} " * 4000})
        db.update("00000001", {"error": "bug0 again"})
        db.delete("00000002")
        db.add_commit(finch_engine.Commit("demo", "abcd01", 1_700_000_000, "Fix it", ["a.cpp"]))
    return folder


def contents(folder):
    with finch_engine.Database(folder) as db:
        versions = [[(v.sequence, v.deleted, v.fields) for v in db.versions(f"{n:08}")]
                    for n in range(1, 702)]
        return versions, db.search("bug0", 10), db.read_commit("demo", "abcd01"), db.last_sequence()


def files(folder):
    return sorted(f.name for f in folder.rglob("*") if f.name != "LOCK")


def test_restores_everything(data, tmp_path):
    saved = backup.save(data, tmp_path / "backups")
    assert files(tmp_path / "backups") == [saved.name]
    backup.restore(tmp_path / "new", saved)
    before = contents(data)
    assert len(before[0][0]) == 2 and before[0][1][0][1]  # An update and a delete.
    assert contents(tmp_path / "new") == before
    # New ids go on from where they were.
    with finch_engine.Database(tmp_path / "new") as db:
        assert db.create({"error": "later"}) == "00000701"


def test_refuses_while_finch_runs(data, tmp_path):
    saved = backup.save(data, tmp_path / "backups")
    with finch_engine.Database(data):
        with pytest.raises(finch_engine.EngineError, match="Stop finch first"):
            backup.save(data, tmp_path / "more")
    assert files(tmp_path / "more") == []
    # Nor can finch start while the files are being copied.
    with finch_engine.FolderLock(data):
        with pytest.raises(finch_engine.EngineError, match="already open"):
            finch_engine.Database(data)
    with pytest.raises(backup.BackupError, match="already a database"):
        backup.restore(data, saved)
    contents(data)


def test_a_bad_backup_leaves_nothing_behind(data, tmp_path):
    good = backup.save(data, tmp_path / "backups").read_bytes()
    bad, new = tmp_path / "bad.tar.gz", tmp_path / "new"

    def refuse(content, why):
        bad.write_bytes(content)
        with pytest.raises(backup.BackupError, match=why):
            backup.restore(new, bad)
        assert files(new) == []

    middle = len(good) // 2
    refuse(b"", "can't read")
    refuse(b"not a backup", "can't read")
    refuse(good[:middle], "can't read")
    refuse(good[:-20], "can't read")
    refuse(good[:-8], "can't read")
    # One bit, anywhere but in gzip's header, which holds only a name and a date.
    for at in range(200, len(good), len(good) // 25):
        refuse(good[:at] + bytes([good[at] ^ 1]) + good[at + 1:], "can't read|not a finch backup")

    def tar(*names, kind=tarfile.REGTYPE):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as file:
            for name in names:
                info = tarfile.TarInfo(name)
                info.type, info.linkname = kind, "/etc/passwd"
                file.addfile(info)
        return out.getvalue()

    refuse(tar(), "no database")
    refuse(tar("000001.sst"), "no database")
    for name in ["../000001.sst", "/000001.sst", "x/000001.manifest", "LOCK", "finch_server.py"]:
        refuse(tar(name), "not a finch backup")
    refuse(tar("000001.manifest", kind=tarfile.SYMTYPE), "not a finch backup")

    # It all comes back once the backup is good.
    bad.write_bytes(good)
    (new / ".restoring").mkdir()  # As if the last one had been killed.
    backup.restore(new, bad)
    assert contents(new) == contents(data)


def test_needs_a_database_to_save(tmp_path):
    for folder in [tmp_path / "missing", tmp_path]:
        with pytest.raises(backup.BackupError, match="no database"):
            backup.save(folder, tmp_path / "backups")
