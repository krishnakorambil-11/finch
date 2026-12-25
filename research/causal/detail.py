"""Have Claude save bugs in more and more detail, then see how far each helps.

    python research/causal/detail.py --out research/data/detail

At each level of detail, Claude saves a project's 4 bugs from their
conversations. New sessions then do the project's tasks with that memory. The
same tasks are also done with perfect records at level 4.

Like run.py, this only says what would run unless given --yes, and carries on
where it left off. report_detail.py scores what it saves. --guess instead asks
every question once with no memory and no way to decline, to see how many can
be guessed.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from bug_memory import LEVELS, READ_TOOLS, SAVE_TOOLS, Record, fields, load_records, save_records
from bugs import DEALT, Bug
from record import Runner
from run import (HERE, Claude, NotIsolated, check_settings, digest, find_claude,
                 read_results, start)
from stories import KINDS, Project, conversation, make_task, projects

PERFECT = "perfect"
SETUPS = (*map(str, LEVELS), PERFECT)
SAVED_BY_CLAUDE = (1, 2, 3, 4)

SAVE_PROMPT = """\
You keep a memory of past bugs for a software team. You are given a finished \
debugging session. Save the bug in one record: fill in every field of your \
tool from what was said. Put in each field only what it asks for, briefly. If \
no field asks for something, leave it out, even if it seems useful. Don't \
guess. Then reply "Done."
"""
TASK_PROMPT = """\
You help a software team. If you have a memory of past bugs, look there \
before you answer, and go by what it says: it is correct, and these systems \
are unusual, so don't guess from general knowledge. If what you find doesn't settle the \
question, or you have no memory, choose E.

End your reply with a line like this: Answer: E
"""
GUESS_PROMPT = """\
Answer every question with the choice that seems most likely to you, even if \
you can only guess. Reply with one line for each question, like this: 12: C
"""


def level_of(setup: str) -> int:
    return 4 if setup == PERFECT else int(setup)


def true_record(bug: Bug, level: int) -> Record:
    """What a saver that made no mistakes would save."""
    everything = {
        "error": f"{bug.part}: {bug.again}. {bug.error}",
        "fix": bug.fix,
        "cause": bug.cause,
        "attempts": "; ".join(bug.attempts) + ". None of these helped.",
        "notes": f"Turned down: {bug.option}, because {bug.reason}.",
        "conversation": conversation(bug),
    }
    return {name: everything[name] for name in fields(level)}


def request_sizes(transcript: Path) -> list[int]:
    """How many tokens Claude was sent, for each request of the session."""
    sizes: dict[str, int] = {}
    for line in transcript.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "assistant":
            usage = event["message"]["usage"]
            sizes[event["message"]["id"]] = sum(usage.get(k) or 0 for k in (
                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return list(sizes.values())


def saved_path(out: Path, project: str, setup: str, n: int) -> Path:
    return out / "saved" / f"{project}-{setup}-{n}.json"


def save_one(project: Project, setup: str, n: int, out: Path, claude: Claude) -> dict[str, Any]:
    transcript = out / "transcripts" / f"save-{project.name}-{setup}-{n}.jsonl"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        path = Path(temp) / "store.json"
        result = start(claude, [str(HERE / "bug_memory.py"), str(path), setup, "write"], SAVE_TOOLS,
                       SAVE_PROMPT, conversation(project.bugs[n]), transcript)
        # Kept as it is, even if there is no record or more than one.
        save_records(saved_path(out, project.name, setup, n), load_records(path))
    return {"project": project.name, "setup": setup, "bug": n, "sizes": request_sizes(transcript), **result}


def build_memory(project: Project, setup: str, out: Path) -> Path:
    """The 12 bugs saved before, and then the 4 that Claude saved, mixed."""
    level = level_of(setup)
    records = [[true_record(b, level)] for b in project.background]
    for n, b in enumerate(project.bugs):
        records.append(load_records(saved_path(out, project.name, setup, n))
                       if setup != PERFECT and level in SAVED_BY_CLAUDE else [true_record(b, level)])
    random.Random(project.name).shuffle(records)
    path = out / "memories" / f"{project.name}-{setup}.json"
    save_records(path, [record for some in records for record in some] if level else [])
    return path


def read_answer(reply: str) -> str | None:
    found = re.findall(r"answer:?[\s*]*\(?([A-E])\b", reply, re.IGNORECASE)
    return found[-1].upper() if found else None


def do_task(project: Project, setup: str, n: int, out: Path, claude: Claude) -> dict[str, Any]:
    task = project.tasks[n]
    transcript = out / "transcripts" / f"task-{project.name}-{setup}-{n}.jsonl"
    level = level_of(setup)
    memory = out / "memories" / f"{project.name}-{setup}.json"
    result = start(claude, [str(HERE / "bug_memory.py"), str(memory.resolve()), str(level), "read"],
                   READ_TOOLS if level else (), TASK_PROMPT, task.text, transcript)
    return {"project": project.name, "number": n, "setup": setup, "kind": task.kind, "part": task.part,
            "answer": task.answer, "chosen": read_answer(result["reply"]),
            "sizes": request_sizes(transcript), **result}


def guess(out: Path, claude: Claude) -> None:
    """One session for each kind of task, as two tasks about the same bug can
    give each other away."""
    def one(kind: str) -> None:
        tasks = [make_task(b, kind) for b in DEALT]
        text = "\n\n".join(f"Question {n}. " + t.text.rsplit("\n", 1)[0] for n, t in enumerate(tasks, 1))
        result = start(claude, [str(HERE / "bug_memory.py"), "none", "0", "read"], (), GUESS_PROMPT, text,
                       out / "transcripts" / f"guess-{kind}.jsonl")
        chosen = dict(re.findall(r"^\W*(\d+)\W+([A-D])\b", result["reply"], re.MULTILINE))
        rows = [{"part": t.part, "kind": kind, "answer": t.answer, "chosen": chosen.get(str(n))}
                for n, t in enumerate(tasks, 1)]
        (out / f"guess-{kind}.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"{kind}: guessed {sum(r['chosen'] == r['answer'] for r in rows)} of {len(rows)} "
              f"({len(rows) / 4:.0f} by chance, {len(chosen)} answered)", flush=True)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, KINDS[:4]))


def main(arguments: list[str] | None = None, command: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="where to save the results")
    parser.add_argument("--practice", action="store_true", help="the practice project, not the real ones")
    parser.add_argument("--guess", action="store_true", help="only see how many answers can be guessed")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--max-turns", type=int, default=30)
    parser.add_argument("--timeout", type=float, default=300, help="seconds for each session")
    parser.add_argument("--jobs", type=int, default=4, help="sessions at a time")
    parser.add_argument("--yes", action="store_true", help="really start them")
    args = parser.parse_args(arguments)

    every = projects(args.practice)
    to_save = [(p, str(level), n) for p in every for level in SAVED_BY_CLAUDE for n in range(len(p.bugs))
               if not saved_path(args.out, p.name, str(level), n).exists()]
    done = {(r["project"], r["setup"], r["number"]) for r in read_results(args.out)}
    # A task's setups run one after another, so a slow hour affects them alike.
    rng = random.Random("order")
    questions = [(p, n) for p in every for n in range(len(p.tasks))]
    rng.shuffle(questions)
    to_do = [(p, setup, n) for p, n in questions for setup in rng.sample(SETUPS, len(SETUPS))
             if (p.name, setup, n) not in done]
    print("This would start 4 sessions" if args.guess else
          f"{len(every)} projects. This would start {len(to_save)} saving sessions and {len(to_do)} task sessions",
          f"with {args.model}.")
    if not args.yes:
        print("Nothing was started. Add --yes to start them: they use your Claude usage.")
        return

    command = command or find_claude()
    claude = Claude(command, args.model, args.max_turns, args.timeout)
    for folder in ("saved", "memories", "transcripts"):
        (args.out / folder).mkdir(parents=True, exist_ok=True)
    try:
        if args.guess:
            guess(args.out, claude)
            return
        version = subprocess.run([*command, "--version"], capture_output=True, text=True, check=True)
        check_settings(args.out, {
            "model": args.model, "max_turns": args.max_turns, "claude": version.stdout.strip(),
            "save_prompt": SAVE_PROMPT, "task_prompt": TASK_PROMPT, "practice": args.practice,
            "code": digest(*(HERE / f"{name}.py" for name in ("bug_memory", "memory", "bugs", "stories")))})
        runner = Runner(args.out, len(to_save))
        runner.all(args.jobs, [lambda a=a: runner.one(
            "saving.jsonl", f"save {a[0].name} {a[1]} {a[2]}",
            lambda: save_one(*a, args.out, claude)) for a in to_save])
        for p in every:
            for setup in SETUPS:
                build_memory(p, setup, args.out)
        tasks = Runner(args.out, len(to_do))
        tasks.all(args.jobs, [lambda a=a: tasks.one(
            "results.jsonl", f"task {a[0].name} {a[1]} {a[2]}",
            lambda: do_task(*a, args.out, claude)) for a in to_do])
    except NotIsolated as error:
        sys.exit(f"Stopped, and nothing from that session was saved: {error}")


if __name__ == "__main__":
    main()
