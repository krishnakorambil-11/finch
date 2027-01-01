"""The finch MCP server: Claude's way into the debug history.

One long-running process opens the database and serves every Claude session
over HTTP, by default on 127.0.0.1 only:

    python server/finch_server.py --data ./finch-data --port 8765

Claude Code then connects to http://127.0.0.1:8765/mcp. To host it for others,
see access.py.

tools/import_git.py sends it git commits, at /commits.

Purge is not offered here. Only the user may purge, with the lsm command,
while the server is stopped.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

import anyio.to_thread
import finch_engine
import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings
from pydantic import BaseModel, BeforeValidator, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from access import AccessError, RequireToken, allowed_addresses, read_tokens, user_of

log = logging.getLogger("uvicorn.error")  # The one uvicorn shows.

VERSION = "1.0.0"

# Fields holding lists. The engine stores strings, so these are kept as JSON
# arrays; their words are still indexed, since the punctuation is skipped.
LIST_FIELDS = ("attempts", "files")
TEXT_FIELDS = ("error", "status", "cause", "fix", "repo", "appeared_in", "fixed_in", "notes",
               "saved_by")

# A bug is open until it is fixed.
Status = Literal["open", "fixed"]

# How a line of a list written as text starts: "1. ", "2) ", "- " or "* ".
BULLET = re.compile(r"\s*(?:\d+[.)]|[-*])\s+")


def to_list(value: Any) -> Any:
    """Claude sometimes writes a list as text. Take it, one item to a line, or
    to a bullet if there are any."""
    if not isinstance(value, str):
        return value
    if "<parameter name=" in value:
        raise ValueError("another field ran into this one: send each field "
                         "separately, and this one as a list of strings")
    lines = [line for line in value.splitlines() if line.strip()]
    bullets = any(BULLET.match(line) for line in lines)
    items: list[str] = []
    for line in lines:
        text = BULLET.sub("", line, count=1).strip()
        if items and bullets and not BULLET.match(line):
            items[-1] += "\n" + text
        else:
            items.append(text)
    return items


# Claude is still told to send a list.
TextList = Annotated[list[str], BeforeValidator(to_list)]

INSTRUCTIONS = """\
finch keeps a history of bugs you have debugged with the user.

Search it when you hit an error: the same bug may have been solved before.
Save a record for a real bug, and update it as you learn more, through to
the fix: then mark it fixed. Include what didn't work, and ideas that were
turned down and why: they are what a later session can't work out by itself.
Every version of a record is kept, so updates and deletes can be undone.

Commits the user imported can be searched too, to find where a bug came in
or what touched a file.
"""


def to_fields(values: dict[str, Any]) -> dict[str, str]:
    """A record as the engine stores it. Empty values are left out."""
    fields = {}
    for name in TEXT_FIELDS:
        if values.get(name):
            fields[name] = values[name]
    for name in LIST_FIELDS:
        if values.get(name):
            fields[name] = json.dumps(values[name])
    return fields


def from_fields(fields: dict[str, str]) -> dict[str, Any]:
    """A record as Claude sees it."""
    record: dict[str, Any] = {}
    for name, value in fields.items():
        record[name] = json.loads(value) if name in LIST_FIELDS else value
    return record


def build_server(db: finch_engine.Database,
                 allowed: TransportSecuritySettings = allowed_addresses()) -> MCPServer:
    server = MCPServer("finch", instructions=INSTRUCTIONS, version=VERSION)

    def engine_call(call, *args):
        # Errors the engine expects (no such record, nothing to search for)
        # go back to Claude as a message it can act on.
        try:
            return call(*args)
        except finch_engine.EngineError as error:
            raise ToolError(str(error)) from error

    def user(context: Context) -> str:
        # From the request itself: one Claude can't claim to be another.
        return user_of(context.request_context.request)

    def note(context: Context, done: str) -> None:
        # A delete has no fields to put a name in, and a restored version keeps
        # the name of who wrote it. So these go in the server's log.
        if name := user(context):
            log.info("%s %s", name, done)

    def require(id: str) -> dict[str, str]:
        fields = engine_call(db.read, id)
        if fields is None:
            raise ToolError(f"no debug record {id}")
        return fields

    @server.tool()
    def save_debug(
        context: Context,
        error: str,
        status: Status = "open",
        cause: str = "",
        fix: str = "",
        attempts: TextList | None = None,
        repo: str = "",
        files: TextList | None = None,
        appeared_in: str = "",
        fixed_in: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        """Save a new debug record and return its id.

        Fill in every field you know, each with only what belongs in it.

        error: the error message or symptom, as seen.
        status: open until the bug is fixed.
        cause: what was actually wrong.
        fix: the change that fixed it.
        attempts: changes that were tried and did not work, in order: a list,
        one string each.
        notes: ideas that were turned down without trying them, and why, so
        that nobody suggests them again. Also anything else worth knowing.
        repo, files: where the bug lives.
        appeared_in, fixed_in: the commits that brought the bug in (if known)
        and that fixed it.
        """
        if not error.strip():
            raise ToolError("error must not be empty")
        values = dict(error=error, status=status, cause=cause, fix=fix,
                      attempts=attempts, repo=repo, files=files,
                      appeared_in=appeared_in, fixed_in=fixed_in, notes=notes,
                      saved_by=user(context))
        return {"id": engine_call(db.create, to_fields(values))}

    @server.tool()
    def update_debug(
        context: Context,
        id: str,
        error: str | None = None,
        status: Status | None = None,
        cause: str | None = None,
        fix: str | None = None,
        attempts: TextList | None = None,
        repo: str | None = None,
        files: TextList | None = None,
        appeared_in: str | None = None,
        fixed_in: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Change some fields of a record; the others stay as they are.

        The fields are those of save_debug. A new value replaces the old one,
        so to add to attempts or notes, send what was there too.

        Give a field as empty to remove it. The old version is kept, so
        read_debug_versions and restore_debug can bring it back.
        """
        record = from_fields(require(id))
        changes = dict(error=error, status=status, cause=cause, fix=fix,
                       attempts=attempts, repo=repo, files=files,
                       appeared_in=appeared_in, fixed_in=fixed_in, notes=notes)
        record.update({k: v for k, v in changes.items() if v is not None})
        record["saved_by"] = user(context)
        if not record.get("error"):
            raise ToolError("error must not be empty")
        fields = to_fields(record)
        engine_call(db.update, id, fields)
        return {"id": id, **from_fields(fields)}

    @server.tool()
    def read_debug(id: str) -> dict[str, Any]:
        """The current version of a record.

        saved_by, if there, is whose token wrote this version.
        """
        return {"id": id, **from_fields(require(id))}

    @server.tool()
    def search_debug(query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Records containing every word in query, newest first.

        Words are matched whole and case is ignored; very common words are
        skipped. Each result has the id, status, error and fix: read_debug has
        the rest.
        """
        if not 1 <= limit <= 100:
            raise ToolError("limit must be from 1 to 100")
        results = []
        for id in engine_call(db.search, query, limit):
            fields = engine_call(db.read, id)
            if fields is None:  # Deleted while we searched.
                continue
            results.append({"id": id, "status": fields.get("status", "open"),
                            "error": fields.get("error", ""),
                            "fix": fields.get("fix", "")})
        return results

    @server.tool()
    def read_debug_versions(id: str) -> list[dict[str, Any]]:
        """Every version of a record, newest first, deletes included.

        Pass a version's sequence to restore_debug to make it current again.
        """
        versions = engine_call(db.versions, id)
        if not versions:
            raise ToolError(f"no debug record {id}")
        return [{"sequence": v.sequence, "deleted": v.deleted,
                 "record": from_fields(v.fields)} for v in versions]

    @server.tool()
    def delete_debug(context: Context, id: str) -> dict[str, Any]:
        """Hide a record from reads and searches. restore_debug undoes it."""
        require(id)
        engine_call(db.delete, id)
        note(context, f"deleted bug {id}")
        return {"id": id, "deleted": True}

    @server.tool()
    def restore_debug(context: Context, id: str, sequence: int) -> dict[str, Any]:
        """Make the version current as of sequence current again."""
        engine_call(db.restore, id, sequence)
        note(context, f"restored bug {id} to version {sequence}")
        return {"id": id, **from_fields(require(id))}

    @server.tool()
    def search_commits(query: str, repo: str = "", limit: int = 10) -> list[dict[str, Any]]:
        """Git commits whose message or changed files contain every word in
        query, newest first. Only those in repo, if given.

        Commits are added by the user running import_git.py in a repo; if
        nothing comes back, that repo may not have been imported.
        """
        if not 1 <= limit <= 100:
            raise ToolError("limit must be from 1 to 100")
        return [commit_result(c) for c in engine_call(db.search_commits, query, repo, limit)]

    @server.tool()
    def engine_stats() -> dict[str, Any]:
        """How the storage engine is doing right now.

        New writes go to an in-memory skip list, which is saved as a table at
        level 0 when it fills up. Tables are merged down into deeper levels,
        each about ten times the size of the one above.

        bloom_filters counts, since the server started, how often a read asked
        a table's filter whether it might hold a key: said_no is how often
        that saved reading the table, and false_positive_rate how often "maybe"
        was wrong when the table didn't have the key.
        """
        levels = engine_call(db.stats)
        skip_list = engine_call(db.skip_list_usage)
        filters = engine_call(db.filter_usage)
        missing = filters.said_no + filters.false_positives
        return {
            "last_sequence": engine_call(db.last_sequence),
            "skip_list": {"bytes": skip_list.bytes, "limit": skip_list.limit,
                          "flushing": skip_list.flushing},
            "bloom_filters": {
                "checks": filters.checks,
                "said_no": filters.said_no,
                "false_positives": filters.false_positives,
                "false_positive_rate":
                    round(filters.false_positives / missing, 4) if missing else None,
            },
            "tables": sum(level.tables for level in levels),
            "bytes": sum(level.bytes for level in levels),
            "levels": [{"level": n, "tables": level.tables, "bytes": level.bytes}
                       for n, level in enumerate(levels)],
        }

    @server.tool()
    def explain_read(id: str) -> dict[str, Any]:
        """Read a debug record's key and say how the engine found it.

        Lists each place the read looked, newest first: the skip list, then
        tables. A table is skipped when the key is outside its range, or when
        its bloom filter says the key isn't there. "not here" for a table
        means its filter guessed wrong: a false positive.
        """
        key = f"debug/{id}"
        explanation = engine_call(db.explain, key)
        steps = []
        for step in explanation.steps:
            where = step.source
            if step.source == "table":
                where = f"table {step.table} (level {step.level})"
            steps.append({"where": where, "result": step.result})
        found = explanation.found
        return {
            "key": key,
            "as_of_sequence": explanation.sequence,
            "found": None if found is None else
                     {"sequence": found.sequence, "deleted": found.deleted},
            "steps": steps,
            "tables_unread": explanation.tables_unread,
            "summary": summarize(steps, found, explanation.tables_unread),
        }

    add_import_routes(server, db, allowed)
    add_health_route(server, db)
    return server


class CommitIn(BaseModel):
    hash: str
    time: int
    message: str
    files: list[str]


class CommitsIn(BaseModel):
    repo: str
    commits: list[CommitIn]


class HashesIn(BaseModel):
    repo: str
    hashes: list[str]


# Far more than import_git.py sends at once.
MAX_IMPORT_BYTES = 32 * 1024 * 1024


def add_import_routes(server: MCPServer, db: finch_engine.Database,
                      allowed: TransportSecuritySettings) -> None:
    """Plain HTTP for import_git.py. Claude has no tool that adds commits."""
    # The library guards only /mcp, so these routes check for themselves.
    guard = TransportSecurityMiddleware(allowed)

    def route(path: str, model: type[BaseModel], work) -> None:
        async def handle(request: Request) -> Response:
            if refusal := await guard.validate_request(request, is_post=True):
                return refusal
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or int(length) > MAX_IMPORT_BYTES:
                return JSONResponse({"error": "the request is too large"}, 413)
            try:
                body = model.model_validate_json(await request.body())
                # In a thread, so that Claude isn't kept waiting meanwhile.
                return JSONResponse(await anyio.to_thread.run_sync(work, body))
            except (ValidationError, finch_engine.EngineError) as error:
                return JSONResponse({"error": str(error)}, 400)

        server.custom_route(path, methods=["POST"])(handle)

    def missing(body: HashesIn) -> dict[str, Any]:
        return {"missing": [h for h in body.hashes if db.read_commit(body.repo, h) is None]}

    def add(body: CommitsIn) -> dict[str, Any]:
        return {"added": sum(
            db.add_commit(finch_engine.Commit(body.repo, c.hash, c.time, c.message, c.files))
            for c in body.commits)}

    route("/commits/missing", HashesIn, missing)
    route("/commits", CommitsIn, add)


def add_health_route(server: MCPServer, db: finch_engine.Database) -> None:
    """For Docker and the like, to ask whether finch still works.

    Anyone may ask, under any name: a health check often uses an address made
    up on the spot. So the answer must never say more than this.
    """
    @server.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> Response:
        try:
            # Waits for the engine's locks, so it also notices an engine that
            # is stuck, not only a server that is.
            await anyio.to_thread.run_sync(db.stats)
        except finch_engine.EngineError:
            return JSONResponse({"status": "failing"}, 503)
        return JSONResponse({"status": "ok"})


# A commit can touch thousands of files; Claude gets the first few.
MAX_FILES = 20


def commit_result(commit) -> dict[str, Any]:
    date = datetime.fromtimestamp(commit.time, timezone.utc)
    result = {
        "repo": commit.repo,
        "hash": commit.hash,
        "date": date.isoformat().replace("+00:00", "Z"),
        "message": commit.message,
        "files": commit.files[:MAX_FILES],
    }
    if len(commit.files) > MAX_FILES:
        result["more_files"] = len(commit.files) - MAX_FILES
    return result


def summarize(steps: list[dict[str, str]], found, tables_unread: int) -> str:
    """One sentence on what a read did."""
    tables = [s for s in steps if s["where"].startswith("table")]
    counts = {result: sum(s["result"] == result for s in tables)
              for result in ("outside range", "filter said no", "not here")}
    parts = [f"looked in {len(steps)} place{'s' if len(steps) != 1 else ''}"]
    if counts["outside range"]:
        parts.append(f"skipped {counts['outside range']} table(s) by key range")
    if counts["filter said no"]:
        parts.append(f"skipped {counts['filter said no']} by bloom filter")
    if counts["not here"]:
        parts.append(f"read {counts['not here']} table(s) for nothing (bloom filter false positives)")
    if found is None:
        parts.append("never found the key")
    else:
        where = steps[-1]["where"]
        if not where.startswith("table"):
            where = "the " + where
        parts.append(f"found {'a delete' if found.deleted else 'it'} in {where}")
    if tables_unread:
        parts.append(f"never had to open {tables_unread} older table(s)")
    sentence = ", ".join(parts)
    return sentence[0].upper() + sentence[1:] + "."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", default=os.environ.get("FINCH_DATA", "finch-data"),
                        help="the database folder (default: $FINCH_DATA or ./finch-data)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="the address to listen on (default: 127.0.0.1, this computer only)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tokens", default=os.environ.get("FINCH_TOKENS"),
                        help="a file of tokens, one of which every request must carry "
                             "(default: $FINCH_TOKENS, or none needed)")
    parser.add_argument("--public-host", default=os.environ.get("FINCH_PUBLIC_HOST"),
                        help="the name others reach this server under, such as "
                             "finch.example.com (default: $FINCH_PUBLIC_HOST)")
    args = parser.parse_args()

    try:
        allowed = allowed_addresses(args.public_host)
        names = read_tokens(args.tokens) if args.tokens else None
        if args.public_host and names is None:
            raise AccessError("a public host needs --tokens, or anyone could read and change the data")
    except AccessError as error:
        parser.error(str(error))

    with finch_engine.Database(args.data) as db:
        app = build_server(db, allowed).streamable_http_app(transport_security=allowed)
        if names is not None:
            app.add_middleware(RequireToken, names=names)
        uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
