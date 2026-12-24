import json
import re
from pathlib import Path

import anyio
import pytest
from generate import make_project
from graph import Fact
from mcp import Client
from memory import COMMON_WORDS, TOOLS, build_server, words
from score import score
from solver import solve

FACTS = [Fact("00000001", "Phones have no storage"),
         Fact("00000002", "The app is small", ("00000001",)),
         Fact("00000003", "The app is fast", ("00000001", "00000002"), retired=True)]


def with_tools(facts, setup, work):
    async def go():
        async with Client(build_server(facts, setup)) as client:
            async def call(tool, **arguments):
                result = await client.call_tool(tool, arguments)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)
                return result.structured_content
            return await work(client, call)
    return anyio.run(go)


@pytest.mark.parametrize("setup", TOOLS)
def test_each_setup_has_only_its_own_tools(setup):
    async def names(client, call):
        return {tool.name for tool in (await client.list_tools()).tools}
    assert with_tools(FACTS, setup, names) == set(TOOLS[setup])


def test_without_causes_nothing_mentions_them():
    async def look(client, call):
        tools = (await client.list_tools()).tools
        found = [await call("search", query="app"), await call("read", id="3"),
                 await call("search", query="00000001"), await call("search", query="caused")]
        return "".join(t.description for t in tools), found
    descriptions, found = with_tools(FACTS, "none", look)
    assert "cause" not in descriptions.lower()
    assert "cause" not in json.dumps(found).lower()
    assert found[2]["matches"] == found[3]["matches"] == 0


def test_text_and_graph_show_the_same_facts():
    async def look(client, call):
        tools = {t.name: t.description for t in (await client.list_tools()).tools}
        return (tools["search"], tools["read"], await call("search", query="app"),
                await call("read", id="3"))
    text = with_tools(FACTS, "text", look)
    assert text == with_tools(FACTS, "graph", look)
    assert text[3] == {"id": "00000003", "text": "The app is fast", "status": "retired",
                       "causes": "Caused by 00000001 and 00000002."}


def test_search_works_as_in_finch():
    async def look(client, call):
        assert [f["id"] for f in (await call("search", query="APP"))["facts"]] == [
            "00000003", "00000002"]  # Newest first.
        assert (await call("search", query="app phones"))["matches"] == 0  # Every word.
        assert (await call("search", query="stor"))["matches"] == 0  # Whole words.
        one = await call("search", query="app", limit=1)
        assert (one["matches"], len(one["facts"])) == (2, 1)
        for bad in ({"query": "the"}, {"query": "app", "limit": 101}):
            with pytest.raises(RuntimeError):
                await call("search", **bad)
        with pytest.raises(RuntimeError, match="no fact 00000009"):
            await call("read", id="9")
    with_tools(FACTS, "text", look)


def test_common_words_are_finchs():
    source = (Path(__file__).parents[2] / "src/records.cpp").read_text(encoding="utf-8")
    listed = source.split("kCommonWords = {")[1].split("}")[0]
    assert set(re.findall(r'"(\w+)"', listed)) == COMMON_WORDS
    assert words("A 2 MB limit") == {"mb", "limit"}


@pytest.mark.parametrize("setup", ["text", "graph"])
@pytest.mark.parametrize("size, number", [(30, 1), (30, 2), (30, 3), (30, 4), (300, 1)])
def test_every_question_can_be_answered(setup, size, number):
    project = make_project(1, size, number)

    async def work(client, call):
        for q in project.questions:
            if q.kind == "lookup":
                fact = next(f for f in project.facts if f.id == q.answer[0])
                found = await call("search", query=fact.text)
                assert q.answer[0] in [f["id"] for f in found["facts"]]
                continue
            reply = json.dumps(await solve(q.text, setup, call))
            assert score(q.answer, reply).exact, q
    with_tools(project.facts, setup, work)
