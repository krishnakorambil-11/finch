"""The project memory an agent uses in a test, in one of three setups.

    python research/causal/memory.py project.json text

    none    search and read; nothing says what caused what
    text    the same, and each fact names its causes in words
    graph   the same as text, plus why, impact and orphans

run.py starts one of these for each session, over stdio. It stands in for finch
until the pilot says whether the C++ version is worth building. Search follows
finch's rules, in src/records.cpp.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from graph import CauseGraph, Fact
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from score import clean_id

SETUPS = ("none", "text", "graph")
TOOLS = {
    "none": ("search", "read"),
    "text": ("search", "read"),
    "graph": ("search", "read", "why", "impact", "orphans"),
}

# The same as kCommonWords in src/records.cpp. A test compares them.
COMMON_WORDS = frozenset("""
    a an and are as at be but by do for from had has have he if in is it its no
    not of on or so that the then there this to was we were what when which
    will with you""".split())


def words(text: str) -> set[str]:
    """The words finch would index text under."""
    return {word for word in re.findall(r"[a-z0-9]+", text.lower())
            if 2 <= len(word) <= 40 and word not in COMMON_WORDS}


def load_facts(path: Path) -> list[Fact]:
    project = json.loads(path.read_text(encoding="utf-8"))
    return [Fact(f["id"], f["text"], tuple(f["causes"]), f["retired"])
            for f in project["facts"]]


def build_server(facts: list[Fact], setup: str) -> MCPServer:
    if setup not in SETUPS:
        raise ValueError(f"no such setup: {setup}")
    server = MCPServer("memory", log_level="WARNING")
    graph = CauseGraph(facts)

    def record(id: str) -> dict[str, Any]:
        fact = graph.facts[id]
        shown = {"id": id, "text": fact.text, "status": "retired" if fact.retired else "live"}
        if setup != "none" and fact.causes:
            shown["causes"] = f"Caused by {' and '.join(fact.causes)}."
        return shown

    # As in finch, a fact's own id isn't among its words.
    index = {id: words(" ".join(v for k, v in record(id).items() if k != "id"))
             for id in graph.facts}

    def require(id: str) -> str:
        id = clean_id(id)
        if id not in graph.facts:
            raise ToolError(f"no fact {id}")
        return id

    def search(query: str, limit: int = 10) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise ToolError("limit must be from 1 to 100")
        wanted = words(query)
        if not wanted:
            raise ToolError(f'nothing to search for in "{query}"')
        found = sorted((id for id in index if wanted <= index[id]), reverse=True)
        return {"matches": len(found), "facts": [record(id) for id in found[:limit]]}

    about_search = """Facts containing every word in query, newest first.

        Words are matched whole and case is ignored; very common words are
        skipped. A fact's text and status (live or retired) are searched.
        matches is how many there are in all; at most limit are returned, and
        limit can be up to 100."""
    if setup != "none":
        about_search += """

        So are its causes, by id: searching for a fact's id finds the facts it
        directly caused, and searching for "caused" finds every fact with
        recorded causes."""
    server.tool(description=about_search)(search)

    @server.tool()
    def read(id: str) -> dict[str, Any]:
        """One fact, by id."""
        return record(require(id))

    if setup != "graph":
        return server

    def at_distance(hops: dict[str, int], ids) -> list[dict[str, Any]]:
        return [{**record(id), "hops": hops[id]} for id in sorted(ids, key=lambda i: (hops[i], i))]

    @server.tool()
    def why(id: str) -> dict[str, Any]:
        """Every recorded cause behind a fact, direct or indirect, nearest
        first. hops is how many steps away each one is."""
        id = require(id)
        hops = graph.why(id)
        return {"fact": record(id), "causes": at_distance(hops, hops)}

    @server.tool()
    def impact(id: str) -> dict[str, Any]:
        """What retiring a fact would affect, directly or indirectly.

        would_lose_reason: live facts that have a reason now, and wouldn't.
        also_downstream: other facts with this one somewhere behind them. They
        keep a reason, or have already lost it or been retired.
        """
        id = require(id)
        hops, lost = graph.downstream(id), graph.loses(id)
        return {"fact": record(id), "would_lose_reason": at_distance(hops, lost),
                "also_downstream": at_distance(hops, set(hops) - lost)}

    @server.tool()
    def orphans() -> dict[str, Any]:
        """Live facts that had recorded causes, and have lost their reason."""
        return {"facts": [record(id) for id in sorted(graph.orphans())]}

    return server


if __name__ == "__main__":
    build_server(load_facts(Path(sys.argv[1])), sys.argv[2]).run()
