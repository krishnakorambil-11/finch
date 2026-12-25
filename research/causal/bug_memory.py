"""A memory of bugs that holds a chosen amount of detail, in a JSON file.

    python research/causal/bug_memory.py store.json 3 write

The levels follow the fields of finch's save_debug:

    0  nothing
    1  error and fix
    2  + cause
    3  + attempts: what was tried and didn't work
    4  + notes: options turned down, and why
    5  the whole conversation instead

As in finch, a search returns only each record's id, error and fix, and the
rest has to be read.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from memory import words

LEVELS = (0, 1, 2, 3, 4, 5)
NAMES = ("nothing", "fix", "+ cause", "+ failed tries", "+ rejected ideas", "whole conversation")
FIELDS = ("error", "fix", "cause", "attempts", "notes")
READ_TOOLS = ("search_debug", "read_debug")
SAVE_TOOLS = ("save_debug",)

Record = dict[str, Any]


def fields(level: int) -> tuple[str, ...]:
    return ("conversation",) if level == 5 else FIELDS[:level + 1] if level else ()


def load_records(path: Path) -> list[Record]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save_records(path: Path, records: list[Record]) -> None:
    path.write_text(json.dumps(records, indent=1) + "\n", encoding="utf-8", newline="\n")


def build_server(path: Path, level: int, mode: str) -> MCPServer:
    server = MCPServer("memory", log_level="WARNING")
    if level == 0:
        return server
    records = load_records(path)

    if mode == "write":
        def save(**values: Any) -> dict[str, str]:
            if not values["error"].strip():
                raise ToolError("error must not be empty")
            records.append(values)
            save_records(path, records)
            return {"id": f"{len(records):08d}"}

        docs = {
            "error": "only the error message and the symptom, as seen, and where. Not the cause, or what was "
                     "tried or suggested.",
            "fix": "only the change that fixed it. Not the cause, or what else was tried or suggested.",
            "cause": "only what was actually wrong. Not what was tried or suggested.",
            "attempts": "only the changes that were tried and did not work, in order. Not ideas that were turned "
                        "down untried.",
            "notes": "only the ideas that were turned down untried, and why.",
        }
        doc = "Save a new debug record and return its id.\n\n" + "\n".join(
            f"{name}: {docs[name]}" for name in fields(level))

        def save_1(error: str, fix: str):
            return save(error=error, fix=fix)

        def save_2(error: str, fix: str, cause: str):
            return save(error=error, fix=fix, cause=cause)

        def save_3(error: str, fix: str, cause: str, attempts: str):
            return save(error=error, fix=fix, cause=cause, attempts=attempts)

        def save_4(error: str, fix: str, cause: str, attempts: str, notes: str):
            return save(error=error, fix=fix, cause=cause, attempts=attempts, notes=notes)

        server.tool(name="save_debug", description=doc)((save_1, save_2, save_3, save_4)[level - 1])
        return server

    ids = {f"{n:08d}": record for n, record in enumerate(records, 1)}

    def brief(id: str) -> dict[str, str]:
        record = ids[id]
        if level == 5:
            # Its first message, up to the pasted log.
            return {"id": id, "conversation": record["conversation"].split("\n\nlog from")[0]}
        return {"id": id, "error": record["error"], "fix": record["fix"]}

    @server.tool()
    def search_debug(query: str, limit: int = 10) -> dict[str, Any]:
        """Search the memory of past bugs, newest first.

        Finds records containing every word in query. Words are matched whole
        and case is ignored, so use two or three distinctive words, and fewer
        or others if nothing comes back. Returns the start of each record; use
        read_debug for all of it.
        """
        wanted = words(query)
        if not wanted:
            raise ToolError(f'nothing to search for in "{query}"')
        found = [id for id in sorted(ids, reverse=True) if wanted <= words(json.dumps(ids[id], ensure_ascii=False)
                                                                          .replace("\\n", " "))]
        return {"matches": len(found), "records": [brief(id) for id in found[:max(1, min(limit, 100))]]}

    @server.tool()
    def read_debug(id: str) -> dict[str, Any]:
        """Everything saved about one past bug, by id."""
        id = id.strip().zfill(8)
        if id not in ids:
            raise ToolError(f"no record {id}")
        return {"id": id, **ids[id]}

    return server


if __name__ == "__main__":
    build_server(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]).run()
