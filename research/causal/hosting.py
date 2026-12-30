"""A crew of ten agents takes turns fixing bugs, each seeing the notes of more
or fewer teammates.

    python research/causal/hosting.py --finch research/data/finch --out research/data/hosting --crews 10

--finch is a folder with finch_server.py and the built finch_engine module.
For every team size the same agents meet the same bugs in the same order. Each
bug is a new Claude session, which starts from what the ones before it saved.

Like team.py, this only says what would run unless given --yes, and carries on
where it left off. report_hosting.py scores what it saves.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from bench import CODE_TOOLS
from crew import SIZES, Crew, crews, sees, task
from record import Runner
from run import HERE, Claude, NotIsolated, check_settings, digest, find_claude, read_results, start
from team import FINCH_TOOLS, load, open_database, store_path

SETUPS = (0, *SIZES)  # 0 is no memory at all.

PROMPT = """\
You are one of the agents that fix bugs in the codebase "{repo}". You are \
given one bug. Fix it so that all of the module's tests pass. The fix is \
small, and always in the module itself. This codebase is unusual: general \
knowledge often doesn't tell what is wrong, so you may have to try several \
things. The tests run on a copy that is thrown away, so nothing you try can do \
damage, and there is nobody to ask. Every one of these bugs can be fixed \
with what you have. Keep going until the tests pass.
"""
MEMORY = """
finch is your memory of past bugs. {whose}

Search it before you change anything. A past bug may have had the same cause \
in another module, or only look the same. When the bug is fixed, save what \
you learned for next time, with repo "{repo}". Commits aren't recorded here.
"""
END = '\nThen reply "Done."\n'


def whose(size: int) -> str:
    return ("It holds what you saved yourself." if size == 1 else
            f"It holds what you and {size - 1} other agent{'s' if size > 2 else ''} saved.")


def steps(transcript: Path) -> list[dict[str, Any]]:
    """For each request of the session: how many tokens Claude was sent, and
    the tools it then called, with the length of what it asked and was told."""
    found: dict[str, dict[str, Any]] = {}
    calls: dict[str, list] = {}
    for line in transcript.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "assistant":
            message = event["message"]
            step = found.setdefault(message["id"], {"calls": []})
            step["size"] = sum(message["usage"].get(k) or 0 for k in (
                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            for block in message["content"]:
                if block["type"] == "tool_use":
                    call = [block["name"].removeprefix("mcp__memory__"), len(json.dumps(block["input"])), 0]
                    calls[block["id"]] = call
                    step["calls"].append(call)
        elif event.get("type") == "user" and isinstance(event["message"]["content"], list):
            for block in event["message"]["content"]:
                if block.get("type") == "tool_result" and block["tool_use_id"] in calls:
                    calls[block["tool_use_id"]][2] = len(json.dumps(block.get("content") or ""))
    return list(found.values())


def one_turn(crew: Crew, size: int, turn: int, out: Path, finch: Path, claude: Claude) -> dict[str, Any]:
    bug = crew.bugs[turn]
    records = load(store_path(out, crew.name, str(size), turn))
    transcript = out / "transcripts" / f"{crew.name}-{size}-{turn}.jsonl"
    system = PROMPT.format(repo=crew.name)
    who = sees(size, bug.agent)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        log = Path(temp) / "log.json"
        server = [str(HERE / "bench.py"), crew.name, str(turn), str(log)]
        if not size:
            result = start(claude, server, CODE_TOOLS, system + END, task(bug), transcript)
        else:
            import finch_engine
            system += MEMORY.format(repo=crew.name, whose=whose(size)) + END
            database, ids = Path(temp) / "db", {}
            with open_database(finch_engine, database) as db:
                for n, record in enumerate(records):
                    if record["agent"] in who:
                        ids[db.create(record["fields"])] = n
            result = start(claude, [*server, str(finch.resolve()), str(database)], (*FINCH_TOOLS, *CODE_TOOLS),
                           system, task(bug), transcript)
            with open_database(finch_engine, database) as db:
                for id, n in ids.items():
                    records[n]["fields"] = db.read(id)
                new = [db.read(f"{n:08d}") for n in range(len(ids) + 1, len(ids) + 20)]
            records = [r for r in records if r["fields"]]
            records += [{"agent": bug.agent, "turn": turn, "fields": f} for f in new if f]
        tries = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
    store_path(out, crew.name, str(size), turn + 1).write_text(
        json.dumps(records, indent=1) + "\n", encoding="utf-8", newline="\n")
    met = {crew.bugs[n].agent for n in crew.met_before(turn)}
    return {"crew": crew.name, "size": size, "turn": turn, "agent": bug.agent, "met_self": bug.agent in met,
            # A teammate whose notes it could search, and any of the ten.
            "met_teammate": bool(met & who - {bug.agent}), "met_anyone": bool(met - {bug.agent}),
            "notes": len(ids) if size else 0, "tries": len(tries), "solved": bool(tries) and tries[-1],
            "steps": steps(transcript), **result}


def main(arguments: list[str] | None = None, command: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--finch", type=Path, required=True, help="the folder with finch's server and engine")
    parser.add_argument("--out", type=Path, required=True, help="where to save the results")
    parser.add_argument("--crews", type=int, default=10, help="how many of the real crews")
    parser.add_argument("--practice", action="store_true", help="the practice crew, not the real ones")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--max-turns", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=600, help="seconds for each session")
    parser.add_argument("--jobs", type=int, default=7, help="sessions at a time")
    parser.add_argument("--yes", action="store_true", help="really start them")
    args = parser.parse_args(arguments)

    every = crews(args.crews, args.practice)
    done = {(r["crew"], r["size"], r["turn"]) for r in read_results(args.out)}
    chains = [(c, size, [n for n in range(len(c.bugs)) if (c.name, size, n) not in done])
              for c in every for size in SETUPS]
    left = sum(len(turns) for *_, turns in chains)
    print(f"{len(every)} crews, {len(done)} sessions saved. This would start {left}, with {args.model}.")
    if not args.yes:
        print("Nothing was started. Add --yes to start them: they use your Claude usage.")
        return

    sys.path.insert(0, str(args.finch.resolve()))
    command = command or find_claude()
    claude = Claude(command, args.model, args.max_turns, args.timeout)
    for folder in ("stores", "transcripts"):
        (args.out / folder).mkdir(parents=True, exist_ok=True)
    version = subprocess.run([*command, "--version"], capture_output=True, text=True, check=True)
    check_settings(args.out, {
        "model": args.model, "max_turns": args.max_turns, "claude": version.stdout.strip(), "practice": args.practice,
        "prompt": PROMPT + MEMORY + END, "finch": digest(args.finch / "finch_server.py"),
        "code": digest(*(HERE / f"{name}.py" for name in ("teams", "crew", "bench", "hosting")))})
    runner = Runner(args.out, left)

    def chain(crew: Crew, size: int, turns: list[int]) -> None:
        # In order: each agent starts from what the ones before it saved.
        for n in turns:
            if not runner.one("results.jsonl", f"{crew.name} {size} {n}",
                              lambda n=n: one_turn(crew, size, n, args.out, args.finch, claude)):
                return

    try:
        runner.all(args.jobs, [lambda c=c: chain(*c) for c in chains])
    except NotIsolated as error:
        sys.exit(f"Stopped, and nothing from that session was saved: {error}")


if __name__ == "__main__":
    main()
