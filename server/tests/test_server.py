"""The MCP server, called the way Claude calls it."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import anyio
import pytest
from mcp import Client
from starlette.testclient import TestClient

import finch_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import finch_server  # noqa: E402

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def db(tmp_path):
    with finch_engine.Database(tmp_path / "db", sync_every_write=False) as db:
        yield db


@pytest.fixture
async def claude(db):
    async with Client(finch_server.build_server(db)) as client:
        yield client


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content[0].text
    content = result.structured_content
    return content["result"] if list(content) == ["result"] else content


async def call_error(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return result.content[0].text


async def test_offers_its_tools_and_no_purge(claude):
    names = {tool.name for tool in (await claude.list_tools()).tools}
    assert names == {"save_debug", "update_debug", "read_debug", "search_debug",
                     "read_debug_versions", "delete_debug", "restore_debug",
                     "search_commits", "engine_stats", "explain_read"}


async def test_saves_and_reads_a_record(claude):
    saved = await call(claude, "save_debug", error="ModuleNotFoundError: finch_engine",
                       cause="the build folder was not on sys.path",
                       fix="set FINCH_ENGINE_PATH",
                       attempts=["reinstalled pybind11", "rebuilt the module"],
                       files=["server/tests/conftest.py"])
    record = await call(claude, "read_debug", id=saved["id"])
    assert record == {"id": saved["id"],
                      "error": "ModuleNotFoundError: finch_engine",
                      "status": "open",
                      "cause": "the build folder was not on sys.path",
                      "fix": "set FINCH_ENGINE_PATH",
                      "attempts": ["reinstalled pybind11", "rebuilt the module"],
                      "files": ["server/tests/conftest.py"]}


async def test_update_changes_only_the_fields_given(claude):
    id = (await call(claude, "save_debug", error="flush hangs", cause="unknown",
                     repo="finch"))["id"]
    await call(claude, "update_debug", id=id, cause="deadlock on the merge lock",
               repo="", attempts=["added logging"])
    assert await call(claude, "read_debug", id=id) == {
        "id": id, "error": "flush hangs", "status": "open",
        "cause": "deadlock on the merge lock",
        "attempts": ["added logging"]}

    versions = await call(claude, "read_debug_versions", id=id)
    assert [v["record"]["cause"] for v in versions] == ["deadlock on the merge lock", "unknown"]
    assert versions[0]["sequence"] > versions[1]["sequence"]


@pytest.mark.parametrize("text, items", [
    ("1. Wider paper: no change.\n2. Smaller logo:\n   same error.\n\n3) New cable.",
     ["Wider paper: no change.", "Smaller logo:\nsame error.", "New cable."]),
    ("- wider paper\n* smaller logo", ["wider paper", "smaller logo"]),
    ("wider paper\nsmaller logo", ["wider paper", "smaller logo"]),
    ("3.5 mm cable", ["3.5 mm cable"]),
    ('["wider paper", "smaller logo"]', ["wider paper", "smaller logo"]),
])
async def test_takes_a_list_written_as_text(claude, text, items):
    # Claude sometimes writes a list this way, and the save used to fail.
    id = (await call(claude, "save_debug", error="buffer overrun", attempts=text,
                     files=text))["id"]
    record = await call(claude, "read_debug", id=id)
    assert (record["attempts"], record["files"]) == (items, items)

    await call(claude, "update_debug", id=id, attempts="", files="a.py")
    record = await call(claude, "read_debug", id=id)
    assert "attempts" not in record and record["files"] == ["a.py"]
    await call(claude, "update_debug", id=id, attempts=text)
    assert (await call(claude, "read_debug", id=id))["attempts"] == items


async def test_refuses_fields_that_ran_together(claude):
    # Seen from Claude: notes ended up inside attempts.
    text = '1. Wider paper.</attempts>\n<parameter name="notes">Rejected: no logo.'
    assert "ran into this one" in await call_error(
        claude, "save_debug", error="buffer overrun", attempts=text)
    assert await call(claude, "search_debug", query="overrun") == []


async def test_says_what_goes_in_each_field(claude):
    tools = {tool.name: tool for tool in (await claude.list_tools()).tools}
    doc = tools["save_debug"].description
    for name in tools["save_debug"].input_schema["properties"]:
        assert name in doc, f"{name} is not explained"
    assert "turned down" in doc
    # Claude is still asked for lists.
    for tool in ("save_debug", "update_debug"):
        for name in ("attempts", "files"):
            kinds = tools[tool].input_schema["properties"][name]["anyOf"]
            assert [kind["type"] for kind in kinds] == ["array", "null"]


async def test_follows_a_bug_through_to_its_fix(claude):
    id = (await call(claude, "save_debug", error="tests hang on windows",
                     appeared_in="1efdc90"))["id"]
    assert [r["status"] for r in await call(claude, "search_debug", query="hang")] == ["open"]

    await call(claude, "update_debug", id=id, status="fixed", fixed_in="d2d5795",
               fix="read files with the engine closed")
    record = await call(claude, "read_debug", id=id)
    assert record["status"] == "fixed"
    assert (record["appeared_in"], record["fixed_in"]) == ("1efdc90", "d2d5795")
    # Status and commits are searchable like everything else.
    assert [r["id"] for r in await call(claude, "search_debug", query="fixed hang")] == [id]
    assert [r["id"] for r in await call(claude, "search_debug", query="d2d5795")] == [id]

    assert "status" in await call_error(claude, "update_debug", id=id, status="done")


async def test_searches_every_field_newest_first(claude):
    first = (await call(claude, "save_debug", error="timeout talking to postgres"))["id"]
    second = (await call(claude, "save_debug", error="connection refused",
                         attempts=["restarted postgres"]))["id"]
    await call(claude, "save_debug", error="timeout in the test runner")

    found = await call(claude, "search_debug", query="Postgres")
    assert [r["id"] for r in found] == [second, first]
    assert found[0] == {"id": second, "status": "open", "error": "connection refused",
                        "fix": ""}

    assert [r["id"] for r in await call(claude, "search_debug", query="postgres timeout")] == [first]
    assert len(await call(claude, "search_debug", query="postgres", limit=1)) == 1


async def test_delete_and_restore(claude):
    id = (await call(claude, "save_debug", error="disk full", fix="cleared the cache"))["id"]
    await call(claude, "delete_debug", id=id)
    assert await call(claude, "search_debug", query="disk") == []
    assert "no debug record" in await call_error(claude, "read_debug", id=id)

    versions = await call(claude, "read_debug_versions", id=id)
    assert [v["deleted"] for v in versions] == [True, False]
    restored = await call(claude, "restore_debug", id=id, sequence=versions[1]["sequence"])
    assert restored == {"id": id, "error": "disk full", "status": "open",
                        "fix": "cleared the cache"}
    assert [r["id"] for r in await call(claude, "search_debug", query="disk")] == [id]


async def test_mistakes_come_back_as_messages(claude):
    assert "no debug record 00000009" in await call_error(claude, "read_debug", id="00000009")
    assert "not a record id" in await call_error(claude, "update_debug", id="x", fix="y")
    assert "no debug record" in await call_error(claude, "delete_debug", id="00000009")
    assert "no debug record" in await call_error(claude, "read_debug_versions", id="00000009")
    assert "error must not be empty" in await call_error(claude, "save_debug", error="  ")
    id = (await call(claude, "save_debug", error="x happened"))["id"]
    assert "error must not be empty" in await call_error(claude, "update_debug", id=id, error="")
    assert "limit" in await call_error(claude, "search_debug", query="x", limit=0)
    assert "nothing to search for" in await call_error(claude, "search_debug", query="the")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RunningServer:
    """The server, started as Claude Code would find it: its own process."""

    def __init__(self, folder, host="127.0.0.1", options=()):
        self.folder = folder
        port = free_port()
        self.base = f"http://127.0.0.1:{port}"
        self.url = self.base + "/mcp"
        self.log = folder.parent / "server.log"
        env = dict(os.environ, PYTHONPATH=os.environ["FINCH_ENGINE_PATH"])
        with open(self.log, "wb") as log:
            self.process = subprocess.Popen(
                [sys.executable, finch_server.__file__, "--data", str(folder),
                 "--host", host, "--port", str(port), *options],
                env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 30
        while True:
            assert self.process.poll() is None, self.log.read_text()
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                return
            except OSError:
                assert time.monotonic() < deadline, "the server did not start"
                time.sleep(0.1)

    def kill(self):
        self.process.kill()
        self.process.wait()

    def open_after_kill(self):
        # On Windows a venv's python.exe is a launcher that runs the real
        # interpreter as a child. That child dies with the launcher, but a
        # moment later, and the database stays locked until it has.
        deadline = time.monotonic() + 10
        while True:
            try:
                return finch_engine.Database(self.folder)
            except finch_engine.EngineError as error:
                if "already open" not in str(error) or time.monotonic() > deadline:
                    raise
                time.sleep(0.1)


@pytest.fixture
def http_server(tmp_path):
    server = RunningServer(tmp_path / "db")
    try:
        yield server
    finally:
        server.kill()


async def test_two_sessions_share_one_server(http_server):
    url = http_server.url
    async with Client(url) as one, Client(url) as two:
        ids = []

        async def save(client, n):
            ids.append((await call(client, "save_debug", error=f"crash number{n}"))["id"])

        async with anyio.create_task_group() as group:
            for n in range(10):
                group.start_soon(save, one if n % 2 else two, n)
        assert len(set(ids)) == 10

        found = await call(two, "search_debug", query="crash", limit=100)
        assert sorted(r["id"] for r in found) == sorted(ids)

    # A record saved through the server is on disk, even after it is killed.
    http_server.kill()
    with http_server.open_after_kill() as db:
        assert len(db.search("crash", 100)) == 10


# In a container the server listens on 0.0.0.0.
@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_refuses_requests_from_websites(tmp_path, host):
    server = RunningServer(tmp_path / "db", host)
    try:
        def status(path, **headers):
            headers = {"Content-Type": "application/json", **headers}
            request = urllib.request.Request(server.base + path, b"{}", headers)
            with pytest.raises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(request, timeout=10)
            refused.value.close()
            return refused.value.code

        for path, local in [("/mcp", 406), ("/commits", 400), ("/commits/missing", 400)]:
            assert status(path, Host="evil.example:8765") == 421
            assert status(path, Origin="http://evil.example") == 403
            # Not refused for where it came from, only for asking nothing sensible.
            assert status(path, Origin="http://localhost:8765") == local
            # What a website can send without the browser asking first.
            assert status(path, **{"Content-Type": "text/plain"}) == 400
    finally:
        server.kill()


def post(server, path, body):
    request = urllib.request.Request(server.base + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, json.load(error)


def test_health_says_when_the_engine_fails(tmp_path):
    db = finch_engine.Database(tmp_path / "db")
    with TestClient(finch_server.build_server(db).streamable_http_app()) as client:
        assert client.get("/health").status_code == 200
        db.close()
        answer = client.get("/health")
        assert (answer.status_code, answer.json()) == (503, {"status": "failing"})


async def test_receives_commits(http_server):
    commit = dict(hash="abcd01", time=1_700_000_000, message="Fix the flüsh", files=["src/a.cpp"])
    ask = dict(repo="demo", hashes=["abcd01", "abcd02"])
    assert post(http_server, "/commits/missing", ask) == (200, {"missing": ["abcd01", "abcd02"]})
    assert post(http_server, "/commits", dict(repo="demo", commits=[commit])) == (200, {"added": 1})
    assert post(http_server, "/commits/missing", ask) == (200, {"missing": ["abcd02"]})
    # The same hash in another repo is another commit.
    assert post(http_server, "/commits/missing", {**ask, "repo": "other"})[1] == {
        "missing": ["abcd01", "abcd02"]}
    async with Client(http_server.url) as client:
        found = await call(client, "search_commits", query="flüsh")
        assert [c["hash"] for c in found] == ["abcd01"]

    code, answer = post(http_server, "/commits", dict(repo="../debug", commits=[commit]))
    assert code == 400 and "not a repo name" in answer["error"]
    code, answer = post(http_server, "/commits", dict(repo="demo", commits=[{"hash": "abcd03"}]))
    assert code == 400 and "message" in answer["error"]


async def test_engine_stats(claude):
    stats = await call(claude, "engine_stats")
    assert stats == {
        "last_sequence": 0,
        "skip_list": {"bytes": 0, "limit": 4 * 1024 * 1024, "flushing": False},
        "bloom_filters": {"checks": 0, "said_no": 0, "false_positives": 0,
                          "false_positive_rate": None},
        "tables": 0, "bytes": 0, "levels": []}
    await call(claude, "save_debug", error="first bug")
    stats = await call(claude, "engine_stats")
    assert stats["last_sequence"] > 0
    assert stats["skip_list"]["bytes"] > 0


async def test_explains_a_read_from_the_skip_list(claude):
    id = (await call(claude, "save_debug", error="fresh bug"))["id"]
    explained = await call(claude, "explain_read", id=id)
    assert explained["key"] == f"debug/{id}"
    assert explained["steps"] == [{"where": "skip list", "result": "found"}]
    assert explained["found"]["deleted"] is False
    assert explained["summary"] == "Looked in 1 place, found it in the skip list."

    await call(claude, "delete_debug", id=id)
    explained = await call(claude, "explain_read", id=id)
    assert explained["found"]["deleted"] is True
    assert "found a delete" in explained["summary"]

    explained = await call(claude, "explain_read", id="00000099")
    assert explained["found"] is None
    assert "never found the key" in explained["summary"]


async def test_explains_a_read_from_the_tables(tmp_path):
    # About 5 MB of records: more than one skip list holds, so the oldest
    # are saved to tables.
    folder = tmp_path / "db"
    padding = "x" * 4000  # Longer than any indexed word.
    with finch_engine.Database(folder, sync_every_write=False) as db:
        ids = [db.create({"error": f"bug number{n}", "notes": padding})
               for n in range(1300)]
    with finch_engine.Database(folder, sync_every_write=False) as db:
        async with Client(finch_server.build_server(db)) as claude:
            stats = await call(claude, "engine_stats")
            assert stats["tables"] >= 1
            assert stats["levels"][0]["tables"] == stats["tables"]

            explained = await call(claude, "explain_read", id=ids[0])
            steps = explained["steps"]
            assert steps[0] == {"where": "skip list", "result": "not here"}
            assert steps[-1]["result"] == "found"
            assert steps[-1]["where"].startswith("table ")
            assert all(s["result"] in ("outside range", "filter said no", "not here")
                       for s in steps[1:-1])
            assert len(steps) - 1 + explained["tables_unread"] == stats["tables"]
            assert explained["found"]["deleted"] is False
            # The record really is the one read.
            assert (await call(claude, "read_debug", id=ids[0]))["error"] == "bug number0"
            assert f"found it in {steps[-1]['where']}" in explained["summary"]

            # Ids only grow, so a saved record is found, or its table reached,
            # before any filter is asked about it. Filters pay off for keys
            # that are missing: every table's range covers these.
            for id in ids:
                await call(claude, "read_debug", id=id)
            for n in range(5000, 5100):
                await call_error(claude, "read_debug", id=f"{n:08d}")
            filters = (await call(claude, "engine_stats"))["bloom_filters"]
            assert filters["checks"] >= 100 * stats["tables"]
            assert filters["said_no"] > 0
            assert 0 <= filters["false_positive_rate"] < 0.05


async def test_searches_commits(db, claude):
    assert await call(claude, "search_commits", query="flush") == []

    db.add_commit(finch_engine.Commit("finch", "aaaa01", 1_766_000_000,
                                      "Flush the skip list", ["src/engine.cpp"]))
    db.add_commit(finch_engine.Commit("finch", "bbbb02", 1_766_100_000,
                                      "Fix a flush that hangs",
                                      [f"src/file{n}.cpp" for n in range(25)]))
    db.add_commit(finch_engine.Commit("website", "cccc03", 1_766_200_000,
                                      "Flush the cache on deploy"))

    found = await call(claude, "search_commits", query="flush")
    assert [c["hash"] for c in found] == ["cccc03", "bbbb02", "aaaa01"]
    assert found[2] == {"repo": "finch", "hash": "aaaa01",
                        "date": "2025-12-17T19:33:20Z",
                        "message": "Flush the skip list",
                        "files": ["src/engine.cpp"]}
    # Long file lists are cut short, and say by how much.
    assert len(found[1]["files"]) == 20 and found[1]["more_files"] == 5

    assert [c["hash"] for c in await call(claude, "search_commits", query="flush",
                                          repo="finch")] == ["bbbb02", "aaaa01"]
    assert [c["hash"] for c in await call(claude, "search_commits", query="engine")] == ["aaaa01"]
    assert len(await call(claude, "search_commits", query="flush", limit=1)) == 1
    assert "not a repo name" in await call_error(claude, "search_commits", query="flush",
                                                 repo="a/b")


def test_commits_from_python(db):
    commit = finch_engine.Commit("finch", "aaaa01", 100, "First commit")
    assert db.add_commit(commit) is True
    assert db.add_commit(commit) is False
    assert db.read_commit("finch", "aaaa01") == commit
    assert db.read_commit("finch", "bbbb02") is None
    with pytest.raises(finch_engine.EngineError, match="not a commit hash"):
        db.add_commit(finch_engine.Commit("finch", "XYZ", 100, "Bad hash"))
