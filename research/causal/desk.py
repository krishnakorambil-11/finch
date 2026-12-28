"""What one agent works with: finch itself, and a tool that tries a change.

    python research/causal/desk.py quarry 7 tries.json finch-folder database

The last two are left out for an agent without a memory. Each change tried is
kept in tries.json, so solving a bug doesn't depend on what Claude says.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from teams import TRIES, Case, make_team, output

TRY_TOOL = "try_change"


def add_trying(server: MCPServer, case: Case, path: Path) -> None:
    tried: list[str] = []

    @server.tool(name=TRY_TOOL)
    def try_change(change: str) -> str:
        """Make one of the changes and run the tests. If the bug is still
        there, the change is undone.

        change: the change, worded as in the list you were given.
        """
        change = change.strip().strip("-.\"' ").lower()
        fits = [c for c in case.changes if c.lower() == change]
        if not fits:
            raise ToolError("that isn't one of the changes: give one as it is worded in the list")
        change = fits[0]
        if case.answer in tried:
            raise ToolError("the bug is already fixed")
        if change in tried:
            raise ToolError("that was tried already, and didn't help")
        if len(tried) == TRIES:
            raise ToolError("no tries left: the bug stays open")
        tried.append(change)
        path.write_text(json.dumps(tried), encoding="utf-8")
        return output(case, change) + ("" if change == case.answer else f" Tries left: {TRIES - len(tried)}.")


def main(team: str, turn: str, tries: str, finch: str = "", database: str = "") -> None:
    case = make_team(team).cases[int(turn)]
    if not finch:
        server = MCPServer("memory", log_level="WARNING")
        add_trying(server, case, Path(tries))
        server.run()
        return
    sys.path.insert(0, finch)
    import finch_engine
    import finch_server
    # Not synced on every write: a crash here only means running it again.
    with finch_engine.Database(database, sync_every_write=False) as db:
        server = finch_server.build_server(db)
        add_trying(server, case, Path(tries))
        server.run()


if __name__ == "__main__":
    main(*sys.argv[1:])
