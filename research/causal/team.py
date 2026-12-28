"""Five agents take turns fixing bugs, sharing more or less of what they save.

    python research/causal/team.py --finch research/data/finch --out research/data/team

--finch is a folder with finch_server.py and the built finch_engine module.
In each setup, a team's agents meet the same bugs in the same order. Each bug
is a new Claude session, which starts from what the ones before it saved.

Like run.py, this only says what would run unless given --yes, and carries on
where it left off. report_team.py scores what it saves.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from desk import TRY_TOOL
from detail import request_sizes
from record import Runner
from run import HERE, Claude, NotIsolated, SessionFailed, check_settings, digest, find_claude, read_results, start
from teams import AGENTS, Team, background, task, teams

# From an agent alone to everything finch would hold.
SETUPS = ("none", "own", "pair", "team", "everything", "perfect")
FINCH_TOOLS = ("save_debug", "update_debug", "read_debug", "search_debug", "read_debug_versions", "delete_debug",
               "restore_debug", "search_commits", "engine_stats", "explain_read")

PROMPT = """\
You are one of five agents that fix bugs in the codebase "{repo}". You are \
given one bug, and changes that might fix it. try_change makes one, runs the \
tests and says whether the bug is gone. One of them does fix it, however \
unlikely it looks: this codebase is unusual, and general knowledge doesn't \
tell which. You have 5 tries. Don't stop before the bug is fixed or they are \
used up.
"""
MEMORY = """
finch is your memory of past bugs. {whose}

Search it before you try anything. A past bug may have had the same cause in \
another part of the code, or only look the same. {found}When the bug is \
fixed, or you are out of tries, save what you learned for next time, with \
repo "{repo}". Commits aren't recorded here.
"""
WHOSE = {
    "own": "It holds what you saved yourself.",
    "pair": "It holds what you and one other agent saved.",
    "team": "It holds what you and the other agents saved.",
    "everything": "It holds what you and the other agents saved, and bugs from other codebases.",
    "perfect": "It holds what you and the other agents saved.",
}
END = '\nThen reply "Done."\n'

# {"agent": who saved it, "turn": when, "fields": as finch stores them}
Record = dict[str, Any]


def store_path(out: Path, team: str, setup: str, turns: int) -> Path:
    """What has been saved after that many turns."""
    return out / "stores" / f"{team}-{setup}-{turns}.json"


def load(path: Path) -> list[Record]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def visible(records: list[Record], setup: str, agent: int) -> list[int]:
    """Which of the records this agent can search."""
    seen = {"own": {agent}, "pair": {agent, (agent + 1) % AGENTS}}.get(setup, set(range(AGENTS)))
    return [n for n, r in enumerate(records) if r["agent"] in seen]


def right_record(team: Team, turn: int, records: list[Record]) -> dict[str, str] | None:
    """The latest record of a bug with the same cause, one that was fixed if
    there is one. This is what a search that never misses would find."""
    met = team.met_before(turn)
    # With the id that finch will give it.
    fits = [{"id": f"{n:08d}", **r["fields"]} for n, r in enumerate(records, 1) if r["turn"] in met]
    return ([f for f in fits if f.get("status") == "fixed"] or fits or [None])[-1]


def open_database(engine, path: Path):
    """The server may take a moment to let go of it."""
    for _ in range(100):
        try:
            return engine.Database(path, sync_every_write=False)
        except engine.EngineError:
            time.sleep(0.1)
    raise SessionFailed("the database stayed locked")


def one_turn(team: Team, setup: str, turn: int, out: Path, finch: Path, claude: Claude) -> dict[str, Any]:
    case = team.cases[turn]
    records = load(store_path(out, team.name, setup, turn))
    transcript = out / "transcripts" / f"{team.name}-{setup}-{turn}.jsonl"
    system, handed = PROMPT.format(repo=team.name), None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        tries = Path(temp) / "tries.json"
        server = [str(HERE / "desk.py"), team.name, str(turn), str(tries)]
        if setup == "none":
            result = start(claude, server, (TRY_TOOL,), system + END, task(case), transcript)
        else:
            import finch_engine
            found = ""
            if setup == "perfect":
                handed = right_record(team, turn, records)
                found = ("It has been searched for you, so don't search again. "
                         + (f"This is the one that matches: {json.dumps(handed)}. " if handed else
                            "Nothing in it has the same cause. "))
            system += MEMORY.format(repo=team.name, whose=WHOSE[setup], found=found) + END
            database, ids = Path(temp) / "db", {}
            with open_database(finch_engine, database) as db:
                for fields in background_fields(team) if setup == "everything" else []:
                    db.create(fields)
                for n in visible(records, setup, case.agent):
                    ids[db.create(records[n]["fields"])] = n
                old = len(ids) + (len(background_fields(team)) if setup == "everything" else 0)
            result = start(claude, [*server, str(finch.resolve()), str(database)], (*FINCH_TOOLS, TRY_TOOL),
                           system, task(case), transcript)
            with open_database(finch_engine, database) as db:
                for id, n in ids.items():
                    records[n]["fields"] = db.read(id)
                new = [db.read(f"{n:08d}") for n in range(old + 1, old + 20)]
            records = [r for r in records if r["fields"]]
            records += [{"agent": case.agent, "turn": turn, "fields": f} for f in new if f]
        tried = json.loads(tries.read_text(encoding="utf-8")) if tries.exists() else []
    store_path(out, team.name, setup, turn + 1).write_text(
        json.dumps(records, indent=1) + "\n", encoding="utf-8", newline="\n")
    return {"team": team.name, "setup": setup, "turn": turn, "kind": case.kind, "agent": case.agent,
            "met_before": len(team.met_before(turn)), "answer": case.answer, "tried": tried,
            "solved": case.answer in tried, "handed": handed is not None,
            "sizes": request_sizes(transcript), **result}


def background_fields(team: Team) -> list[dict[str, str]]:
    import finch_server
    return [finch_server.to_fields(r) for r in background(team)]


def main(arguments: list[str] | None = None, command: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--finch", type=Path, required=True, help="the folder with finch's server and engine")
    parser.add_argument("--out", type=Path, required=True, help="where to save the results")
    parser.add_argument("--practice", action="store_true", help="the practice team, not the real ones")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--max-turns", type=int, default=40)
    parser.add_argument("--timeout", type=float, default=300, help="seconds for each session")
    parser.add_argument("--jobs", type=int, default=6, help="sessions at a time")
    parser.add_argument("--yes", action="store_true", help="really start them")
    args = parser.parse_args(arguments)

    every = teams(args.practice)
    done = {(r["team"], r["setup"], r["turn"]) for r in read_results(args.out)}
    chains = [(t, setup, [n for n in range(len(t.cases)) if (t.name, setup, n) not in done])
              for t in every for setup in SETUPS]
    left = sum(len(turns) for *_, turns in chains)
    print(f"{len(every)} teams, {len(done)} sessions saved. This would start {left}, with {args.model}.")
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
        "code": digest(*(HERE / f"{name}.py" for name in ("teams", "desk", "team")))})
    runner = Runner(args.out, left)

    def chain(team: Team, setup: str, turns: list[int]) -> None:
        # In order: each agent starts from what the ones before it saved.
        for n in turns:
            if not runner.one("results.jsonl", f"{team.name} {setup} {n}",
                              lambda n=n: one_turn(team, setup, n, args.out, args.finch, claude)):
                return

    try:
        runner.all(args.jobs, [lambda c=c: chain(*c) for c in chains])
    except NotIsolated as error:
        sys.exit(f"Stopped, and nothing from that session was saved: {error}")


if __name__ == "__main__":
    main()
