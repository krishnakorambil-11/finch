import threading

import pytest

import finch_engine
from finch_engine import Database, EngineError


@pytest.fixture
def db(tmp_path):
    # Tests don't need to survive power cuts, and syncing is slow.
    with Database(tmp_path / "data", sync_every_write=False) as db:
        yield db


def test_saves_reads_and_updates(db):
    record_id = db.create({"error": "timeout connecting to postgres"})
    assert record_id == "00000001"
    assert db.read(record_id) == {"error": "timeout connecting to postgres"}
    db.update(record_id, {"error": "timeout", "fix": "raise the pool size"})
    assert db.read(record_id) == {"error": "timeout", "fix": "raise the pool size"}
    assert db.read("00000099") is None


def test_search_finds_every_word_newest_first(db):
    a = db.create({"error": "postgres timeout"})
    b = db.create({"error": "postgres password rejected"})
    assert db.search("postgres") == [b, a]
    assert db.search("postgres timeout") == [a]
    assert db.search("postgres", limit=1) == [b]


def test_versions_delete_and_restore(db):
    record_id = db.create({"error": "disk full"})
    created = db.last_sequence()
    db.delete(record_id)
    assert db.read(record_id) is None
    versions = db.versions(record_id)
    assert [v.deleted for v in versions] == [True, False]
    assert versions[1].sequence == created
    assert versions[1].fields == {"error": "disk full"}
    db.restore(record_id, created)
    assert db.read(record_id) == {"error": "disk full"}


def test_errors_are_raised(db):
    with pytest.raises(EngineError, match="no record"):
        db.update("00000099", {"error": "x"})
    with pytest.raises(EngineError, match="not a record id"):
        db.read("../1")
    with pytest.raises(EngineError, match="nothing to search for"):
        db.search("the of")
    assert issubclass(EngineError, RuntimeError)


def test_purge_is_not_offered(db):
    # Only the lsm command may purge, never Claude through the server.
    assert not hasattr(db, "purge")
    assert not hasattr(finch_engine, "purge")


def test_one_open_at_a_time_and_closing(tmp_path):
    first = Database(tmp_path / "data", sync_every_write=False)
    with pytest.raises(EngineError, match="already open"):
        Database(tmp_path / "data")
    record_id = first.create({"error": "kept"})
    first.close()
    with pytest.raises(EngineError, match="closed"):
        first.read(record_id)
    with Database(tmp_path / "data") as again:
        assert again.read(record_id) == {"error": "kept"}
        assert again.stats() == []  # Still all in the skip list: no tables.


def test_threads_share_one_database(db):
    def work(thread):
        for i in range(50):
            db.create({"error": f"shared thread{thread} item{i}"})

    threads = [threading.Thread(target=work, args=(t,)) for t in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    found = db.search("shared", limit=1000)
    assert len(found) == 400
    assert len(set(found)) == 400  # Every id handed out once.
    assert db.search("thread3 item49") != []
