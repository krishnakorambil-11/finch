"""What an agent of the crew works with: finch itself, and a small codebase to
read, change and test.

    python research/causal/bench.py maple 7 log.json finch-folder database

The last two are left out for an agent without a memory. Every run of the
tests is kept in log.json, so a bug counts as solved when its tests pass,
whatever Claude says.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from crew import MOST_TRIES, Bug, files, make_crew, report

CODE_TOOLS = ("list_files", "read_file", "edit_file", "run_tests")


def add_code(server: MCPServer, bug: Bug, log: Path) -> None:
    texts = files(bug)
    code = f"src/{bug.module}.py"
    tested, tries = texts[code], []

    @server.tool()
    def list_files() -> list[str]:
        """The files that have to do with this bug."""
        return list(texts)

    @server.tool()
    def read_file(path: str) -> str:
        """Read a file.

        path: as list_files gives it.
        """
        if path not in texts:
            raise ToolError(f"there is no {path}; list_files says what there is")
        return texts[path]

    @server.tool()
    def edit_file(path: str, old: str, new: str) -> str:
        """Replace text in a file. Only the module itself can be changed.

        old: the exact text to replace. It has to occur exactly once.
        new: what to put in its place.
        """
        if path not in texts:
            raise ToolError(f"there is no {path}; list_files says what there is")
        if path != code:
            raise ToolError(f"{path} belongs to another team: change {code} instead")
        if not old or texts[path].count(old) != 1:
            raise ToolError(f"old occurs {texts[path].count(old) if old else 0} times in {path}, not once")
        texts[path] = texts[path].replace(old, new)
        return "Changed."

    @server.tool()
    def run_tests() -> str:
        """Run the module's tests, with the code as it is now."""
        nonlocal tested
        solved = bool(tries) and tries[-1]
        if texts[code] != tested and not solved:
            if len(tries) == MOST_TRIES:
                raise ToolError("the test service is closed for today: leave the bug open")
            tries.append(report(bug, texts[code])[0])
            log.write_text(json.dumps(tries), encoding="utf-8")
        tested = texts[code]
        return report(bug, tested)[1]


def main(crew: str, turn: str, log: str, finch: str = "", database: str = "") -> None:
    bug = make_crew(crew).bugs[int(turn)]
    if not finch:
        server = MCPServer("memory", log_level="WARNING")
        add_code(server, bug, Path(log))
        server.run()
        return
    sys.path.insert(0, finch)
    import finch_engine
    import finch_server
    # Not synced on every write: a crash here only means running it again.
    with finch_engine.Database(database, sync_every_write=False) as db:
        server = finch_server.build_server(db)
        add_code(server, bug, Path(log))
        server.run()


if __name__ == "__main__":
    main(*sys.argv[1:])
