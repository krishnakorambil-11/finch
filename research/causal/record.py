"""Have Claude record a project from conversations, then ask it questions.

    python research/causal/record.py --projects research/data/recording --out research/data/recorded

For each project, Claude reads its conversations one at a time, each in a new
session, and keeps a memory with links or with words. New sessions then answer
the project's questions from each memory, and from a perfect one.

Like run.py, this only says what would run unless given --yes, and carries on
where it left off. report_recording.py scores what it saves.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from conversations import CONVERSATIONS, load
from notebook import KINDS, READ_TOOLS, WRITE_TOOLS, load_store, perfect_store, save_store
from run import (HERE, MAX_FAILURES, SYSTEM_PROMPT, Claude, NotIsolated, SessionFailed,
                 check_settings, digest, find_claude, read_results, start)

SETUPS = (*KINDS, "perfect")
RECORDER_PROMPT = """\
You keep the memory of a software project. You are given one conversation \
between a developer and Claude, and tools for the memory. Earlier \
conversations are already in it.

Record what the conversation says about the project:
- each decision and each circumstance the project has to live with, as a fact \
of its own;
- what directly caused each fact, whenever someone says so, also when the fact \
or its cause was saved earlier;
- facts that are no longer true, by retiring them.

Look up what is already saved, so that nothing is saved twice. Record only \
what was said: don't guess at causes, and leave out everyday work such as \
running tests. Later, others will use this memory to find out why things are \
as they are, and what would lose its reason if something changed.

When everything is recorded, reply "Done."
"""


def store_path(out: Path, project: str, kind: str, conversations: int) -> Path:
    """The memory after that many conversations."""
    return out / "stores" / f"{project}-{kind}-{conversations}.json"


def record_one(path: Path, kind: str, number: int, out: Path, claude: Claude) -> dict[str, Any]:
    """Conversation `number`, from 1. Its result is saved only if it ends well,
    so a broken session leaves nothing half recorded."""
    _, told = load(path)
    name = f"{path.stem}-{kind}-{number}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        working = Path(temp) / "store.json"
        if number > 1:
            shutil.copy(store_path(out, path.stem, kind, number - 1), working)
        result = start(claude, [str(HERE / "notebook.py"), str(working), kind, "write"],
                       WRITE_TOOLS, RECORDER_PROMPT, told.texts[number - 1],
                       out / "transcripts" / f"record-{name}.jsonl")
        save_store(store_path(out, path.stem, kind, number), load_store(working))
    return {"project": path.stem, "setup": kind, "conversation": number, **result}


def ask_one(path: Path, setup: str, number: int, out: Path, claude: Claude) -> dict[str, Any]:
    project = json.loads(path.read_text(encoding="utf-8"))
    question = project["questions"][number]
    if setup == "perfect":
        store, kind = out / "stores" / f"{path.stem}-perfect.json", "links"
    else:
        store, kind = store_path(out, path.stem, setup, CONVERSATIONS), setup
    result = start(claude, [str(HERE / "notebook.py"), str(store.resolve()), kind, "read"],
                   READ_TOOLS, SYSTEM_PROMPT + project["rules"], question["text"],
                   out / "transcripts" / f"ask-{path.stem}-{number}-{setup}.jsonl")
    return {"project": path.stem, "number": number, "setup": setup,
            **{k: question[k] for k in ("kind", "depth", "answer")}, **result}


class Runner:
    """Runs sessions in several threads, and stops them all if it must."""

    def __init__(self, out: Path, total: int):
        self.out, self.total = out, total
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.done = self.failures = self.failed = 0

    def one(self, file: str, name: str, work) -> bool:
        """Run and save one session. False if it failed or we are stopping."""
        if self.stop.is_set():
            return False
        try:
            row = work()
        except SessionFailed as error:
            with self.lock:
                self.failed += 1
                self.failures += 1
                print(f"FAILED {name}: {error}", flush=True)
                if self.failures >= MAX_FAILURES:
                    self.stop.set()
            return False
        except BaseException:
            self.stop.set()
            raise
        with self.lock:
            self.failures = 0
            self.done += 1
            with open(self.out / file, "a", encoding="utf-8", newline="\n") as saved:
                saved.write(json.dumps(row) + "\n")
            print(f"{self.done}/{self.total} {name}: {len(row['tool_calls'])} tool calls, "
                  f"{row['seconds']:.0f}s", flush=True)
        return True

    def all(self, jobs: int, work: list) -> None:
        with ThreadPoolExecutor(jobs) as pool:
            for future in [pool.submit(each) for each in work]:
                future.result()
        if self.failed:
            sys.exit(f"{self.failed} failed and weren't saved. Run this again to retry them.")


def main(arguments: list[str] | None = None, command: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--projects", type=Path, required=True, help="the folder generate.py wrote")
    parser.add_argument("--out", type=Path, required=True, help="where to save the results")
    parser.add_argument("--only", nargs="+", help="names of the projects to run now")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--max-turns", type=int, default=60)
    parser.add_argument("--timeout", type=float, default=600, help="seconds for each session")
    parser.add_argument("--jobs", type=int, default=3, help="sessions at a time")
    parser.add_argument("--yes", action="store_true", help="really start them")
    args = parser.parse_args(arguments)

    everything = sorted(args.projects.glob("*.json"))
    projects = [p for p in everything if not args.only or p.stem in args.only]
    if not projects:
        sys.exit("no such projects; make some with generate.py")
    to_record = [(p, kind) for p in projects for kind in KINDS]
    missing = {(p, kind): [n for n in range(1, CONVERSATIONS + 1)
                           if not store_path(args.out, p.stem, kind, n).exists()]
               for p, kind in to_record}
    asked = {(r["project"], r["number"], r["setup"]) for r in read_results(args.out)}
    to_ask = [(p, setup, n) for p in projects
              for n in range(len(json.loads(p.read_text(encoding="utf-8"))["questions"]))
              for setup in SETUPS if (p.stem, n, setup) not in asked]
    recording = sum(map(len, missing.values()))
    print(f"{len(projects)} projects. This would start {recording} recording sessions and "
          f"{len(to_ask)} question sessions, with {args.model}.")
    if not args.yes:
        print("Nothing was started. Add --yes to start them: they use your Claude usage.")
        return

    command = command or find_claude()
    claude = Claude(command, args.model, args.max_turns, args.timeout)
    for folder in ("stores", "transcripts"):
        (args.out / folder).mkdir(parents=True, exist_ok=True)
    version = subprocess.run([*command, "--version"], capture_output=True, text=True, check=True)
    check_settings(args.out, {
        "model": args.model, "max_turns": args.max_turns, "claude": version.stdout.strip(),
        "recorder_prompt": RECORDER_PROMPT, "system_prompt": SYSTEM_PROMPT,
        "code": digest(*(HERE / f"{name}.py" for name in (
            "notebook", "memory", "graph", "conversations"))),
        "projects": {p.stem: digest(p) for p in everything}})
    for path in projects:
        save_store(args.out / "stores" / f"{path.stem}-perfect.json", perfect_store(load(path)[0]))

    def chain(path: Path, kind: str) -> None:
        # In order: each conversation starts from the memory the last one left.
        for n in missing[path, kind]:
            if not runner.one("recording.jsonl", f"record {path.stem} {kind} {n}",
                              lambda n=n: record_one(path, kind, n, args.out, claude)):
                return

    def question(path: Path, setup: str, n: int) -> None:
        runner.one("results.jsonl", f"ask {path.stem} {n} {setup}",
                   lambda: ask_one(path, setup, n, args.out, claude))

    try:
        runner = Runner(args.out, recording)
        runner.all(args.jobs, [lambda p=p, k=k: chain(p, k) for p, k in to_record])
        runner = Runner(args.out, len(to_ask))
        runner.all(args.jobs, [lambda a=a: question(*a) for a in to_ask])
    except NotIsolated as error:
        sys.exit(f"Stopped, and nothing from that session was saved: {error}")


if __name__ == "__main__":
    main()
