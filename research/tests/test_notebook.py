import json

import anyio
import pytest
from conversations import Conversations, Told
from graph import Fact
from mcp import Client
from notebook import READ_TOOLS, WRITE_TOOLS, build_server, load_store
from report_recording import compare, score_row


def use(path, kind, writable, work):
    async def go():
        async with Client(build_server(path, kind, writable)) as client:
            async def call(tool, **arguments):
                result = await client.call_tool(tool, arguments)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)
                return result.structured_content
            return await work(client, call)
    return anyio.run(go)


@pytest.mark.parametrize("kind", ["links", "words"])
def test_only_a_recorder_can_write(tmp_path, kind):
    async def names(client, call):
        return {t.name for t in (await client.list_tools()).tools}
    assert use(tmp_path / "s", kind, False, names) == set(READ_TOOLS)
    assert use(tmp_path / "s", kind, True, names) == set(WRITE_TOOLS)


def test_links(tmp_path):
    path = tmp_path / "store.json"

    async def write(client, call):
        await call("save_fact", text="Phones have no storage")
        assert await call("save_fact", text="The app is small", causes=["1", "00000001"]) == {
            "id": "00000002", "text": "The app is small", "status": "live",
            "causes": "Caused by 00000001."}
        with pytest.raises(RuntimeError, match="no fact 00000009"):
            await call("save_fact", text="x", causes=["9"])
        with pytest.raises(RuntimeError, match="its own causes"):
            await call("update_fact", id="1", causes=["2"])
        await call("update_fact", id="2", text="The app is tiny")
        await call("retire_fact", id="1")
    use(path, "links", True, write)
    # A refused change leaves nothing behind.
    assert load_store(path) == {
        "00000001": {"text": "Phones have no storage", "retired": True, "causes": []},
        "00000002": {"text": "The app is tiny", "retired": False, "causes": ["00000001"]}}

    async def look(client, call):
        assert (await call("search", query="00000001"))["matches"] == 1
        assert (await call("search", query="retired"))["facts"][0]["id"] == "00000001"
    use(path, "links", False, look)


def test_words(tmp_path):
    async def work(client, call):
        saved = await call("save_fact", text="The app is small", cause="Phones have no storage")
        assert saved["cause"] == "Phones have no storage"
        assert (await call("search", query="phones"))["matches"] == 1
        await call("update_fact", id="1", cause="")
        assert "cause" not in await call("read", id="1")
    use(tmp_path / "s", "words", True, work)


FACTS = [Fact("00000001", "Auditors in Lima want every change on paper"),
         Fact("00000002", "The tag editor is written in Go", ("00000001",)),
         Fact("00000003", "The tag editor exports CSV", ("00000002",), retired=True)]
TOLD = Conversations([], [Told("00000002", "00000001", "same", "loose", 0),
                          Told("00000003", "00000002", "later", "outright", 1)],
                     [("00000003", "00000001")])


def test_what_was_recorded_is_compared_with_the_truth():
    # Other ids, other words, one fact twice, one invented, one cause wrong.
    store = {
        "00000001": {"text": "Tag editor written in Go", "retired": True, "causes": ["00000002"]},
        "00000002": {"text": "Lima auditors want every change on paper", "retired": False, "causes": []},
        "00000003": {"text": "The tag editor now exports CSV files", "retired": False, "causes": ["00000002"]},
        "00000004": {"text": "Tag editor: Go", "retired": False, "causes": []},
        "00000005": {"text": "The build failed", "retired": False, "causes": []}}
    r = compare(store, FACTS, TOLD, links=True)
    assert (r.facts_found, r.invented) == (3, ["The build failed"])
    assert r.causes == [("same", "loose", True), ("later", "outright", False)]
    assert (r.recorded_causes, r.trapped) == (2, 1)
    assert r.wrong[0].startswith("trap:")
    assert (r.retired_found, r.retired_true, r.retired_wrongly) == (0, 1, 1)

    row = {"setup": "links", "answer": ["00000002"], "reply": '{"ids": ["1"]}'}
    assert score_row(row, store, FACTS).exact
    # An invented fact in an answer is a wrong one.
    assert score_row({**row, "reply": '{"ids": ["1", "5"]}'}, store, FACTS).f1 == pytest.approx(2 / 3)
    assert not score_row({**row, "reply": json.dumps("no")}, store, FACTS).answered
