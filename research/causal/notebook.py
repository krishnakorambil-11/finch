"""A project memory that Claude writes itself, kept in a JSON file.

    python research/causal/notebook.py store.json links write

    links   a cause is recorded as the id of another fact
    words   a cause is recorded as a sentence, as in finch today

With `read` instead of `write`, only search and read are offered. record.py
starts one of these for each session. Search is the same as in memory.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from graph import CauseGraph, Fact
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from memory import words
from score import clean_id

KINDS = ("links", "words")
READ_TOOLS = ("search", "read")
WRITE_TOOLS = (*READ_TOOLS, "save_fact", "update_fact", "retire_fact")

# A store is {id: {"text", "retired", and "causes" (ids) or "cause" (words)}}.
Store = dict[str, dict[str, Any]]


def load_store(path: Path) -> Store:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_store(path: Path, store: Store) -> None:
    path.write_text(json.dumps(store, indent=1) + "\n", encoding="utf-8", newline="\n")


def perfect_store(facts: list[Fact]) -> Store:
    """What a recorder that made no mistakes would leave, with links."""
    return {f.id: {"text": f.text, "retired": f.retired, "causes": list(f.causes)} for f in facts}


def build_server(path: Path, kind: str, writable: bool) -> MCPServer:
    if kind not in KINDS:
        raise ValueError(f"no such kind: {kind}")
    links = kind == "links"
    server = MCPServer("memory", log_level="WARNING")
    store = load_store(path)

    def record(id: str) -> dict[str, Any]:
        fact = store[id]
        shown = {"id": id, "text": fact["text"], "status": "retired" if fact["retired"] else "live"}
        if links and fact["causes"]:
            shown["causes"] = f"Caused by {' and '.join(fact['causes'])}."
        elif not links and fact["cause"]:
            shown["cause"] = fact["cause"]
        return shown

    def require(id: str) -> str:
        id = clean_id(id)
        if id not in store:
            raise ToolError(f"no fact {id}")
        return id

    def check_causes(id: str, causes: list[str]) -> list[str]:
        causes = list(dict.fromkeys(require(cause) for cause in causes))
        others = {i: Fact(i, "", tuple(f["causes"])) for i, f in store.items()}
        others[id] = Fact(id, "", tuple(causes))
        try:
            CauseGraph(others.values())
        except ValueError:
            raise ToolError("a fact can't be among its own causes") from None
        return causes

    def search(query: str, limit: int = 10) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise ToolError("limit must be from 1 to 100")
        wanted = words(query)
        if not wanted:
            raise ToolError(f'nothing to search for in "{query}"')
        found = [id for id in sorted(store, reverse=True)
                 if wanted <= words(" ".join(v for k, v in record(id).items() if k != "id"))]
        return {"matches": len(found), "facts": [record(id) for id in found[:limit]]}

    server.tool(description="""Facts containing every word in query, newest first.

        Words are matched whole and case is ignored; very common words are
        skipped. A fact's text and status (live or retired) are searched.
        matches is how many there are in all; at most limit are returned, and
        limit can be up to 100.

        """ + ("""So are its causes, by id: searching for a fact's id finds the facts it
        directly caused, and searching for "caused" finds every fact with
        recorded causes.""" if links else """So is its cause, as it was written down."""))(search)

    @server.tool()
    def read(id: str) -> dict[str, Any]:
        """One fact, by id."""
        return record(require(id))

    if not writable:
        return server

    def add(text: str, **cause: Any) -> dict[str, Any]:
        if not text.strip():
            raise ToolError("text must not be empty")
        id = f"{len(store) + 1:08d}"
        if links:
            cause["causes"] = check_causes(id, cause["causes"])
        store[id] = {"text": text.strip(), "retired": False, **cause}
        save_store(path, store)
        return record(id)

    def change(id: str, text: str | None, name: str, cause: Any) -> dict[str, Any]:
        id = require(id)
        if text is not None and not text.strip():
            raise ToolError("text must not be empty")
        if cause is not None:
            store[id][name] = check_causes(id, cause) if links else cause.strip()
        if text is not None:
            store[id]["text"] = text.strip()
        save_store(path, store)
        return record(id)

    if links:
        @server.tool()
        def save_fact(text: str, causes: list[str] | None = None) -> dict[str, Any]:
            """Save one new fact, and return it with its id.

            text: the fact alone, in one sentence.
            causes: the ids of the saved facts that directly caused it. Leave
            it out if nobody said why.
            """
            return add(text, causes=causes or [])

        @server.tool()
        def update_fact(id: str, text: str | None = None,
                        causes: list[str] | None = None) -> dict[str, Any]:
            """Change a saved fact, for example when its cause comes up later.

            causes replaces all the causes it had, so include those too.
            """
            return change(id, text, "causes", causes)
    else:
        @server.tool()
        def save_fact(text: str, cause: str = "") -> dict[str, Any]:
            """Save one new fact, and return it with its id.

            text: the fact alone, in one sentence.
            cause: what directly caused it, in words. Leave it out if nobody
            said why.
            """
            return add(text, cause=cause.strip())

        @server.tool()
        def update_fact(id: str, text: str | None = None,
                        cause: str | None = None) -> dict[str, Any]:
            """Change a saved fact, for example when its cause comes up later.

            cause replaces what was there, so include that too.
            """
            return change(id, text, "cause", cause)

    @server.tool()
    def retire_fact(id: str) -> dict[str, Any]:
        """Mark a fact as no longer true. It stays in the memory."""
        id = require(id)
        store[id]["retired"] = True
        save_store(path, store)
        return record(id)

    return server


if __name__ == "__main__":
    build_server(Path(sys.argv[1]), sys.argv[2], sys.argv[3] == "write").run()
