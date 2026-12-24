"""Ask Claude a project's questions, in each setup, and save what it says.

    python research/causal/run.py --projects research/data --out research/data/pilot

That only says what would run. Each question in each setup is a new Claude
session, which costs usage, so nothing starts without --yes. Sessions already
saved are skipped: after an interruption, run the same command again.

Needs the packages in server/requirements.txt, and the Claude Code command
(`claude`), signed in. report.py scores what this saves.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from memory import SETUPS, TOOLS

HERE = Path(__file__).resolve().parent
# The same in every setup, before the project's rules.
SYSTEM_PROMPT = """\
You answer questions about a software project from its recorded facts. Look \
them up with your tools, and answer only from what they say: the facts are \
unusual, so don't guess.

"""
# Stop once this many sessions in a row fail: it won't fix itself.
MAX_FAILURES = 3


class SessionFailed(Exception):
    """The session broke, so it says nothing about the setup. Not saved."""


class NotIsolated(Exception):
    """Claude had other tools than the setup's, so no result can be trusted."""


@dataclass(frozen=True)
class Session:
    project: Path
    number: int  # Of the question, from 0.
    question: dict[str, Any]
    rules: str
    setup: str

    @property
    def key(self) -> tuple[str, int, str]:
        return self.project.stem, self.number, self.setup


def plan(projects: list[Path], setups: list[str]) -> list[Session]:
    """Every session, in a random order that is always the same. A question's
    setups run one after another, so a slow hour affects them all alike."""
    rng = random.Random("order")
    questions = []
    for path in projects:
        project = json.loads(path.read_text(encoding="utf-8"))
        questions += [(path, n, q, project["rules"]) for n, q in enumerate(project["questions"])]
    rng.shuffle(questions)
    sessions = []
    for path, number, question, rules in questions:
        order = rng.sample(setups, len(setups))
        sessions += [Session(path, number, question, rules, setup) for setup in order]
    return sessions


def find_claude() -> list[str]:
    found = shutil.which("claude")
    if found is None:
        sys.exit("the claude command was not found")
    # On Windows, npm installs a .cmd that starts the real program. Stopping
    # the .cmd would leave that running, so start it directly.
    real = Path(found).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    return [str(real if real.exists() else found)]


def clean_environment() -> dict[str, str]:
    """Without the user's own instructions, memory and connectors. Theirs may
    tell Claude to search the real finch first."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "CLAUDE_CODE_EFFORT_LEVEL", "MAX_THINKING_TOKENS")}
    return env | {
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        # Offer the memory tools from the start, not through a tool search.
        "ENABLE_TOOL_SEARCH": "false",
    }


@dataclass(frozen=True)
class Claude:
    """How to start Claude. The same for every session in a run."""
    command: list[str]
    model: str
    max_turns: int
    timeout: float


def ask(session: Session, claude: Claude, transcript: Path) -> dict[str, Any]:
    """Run one session, and return what to save about it."""
    return start(claude, [str(HERE / "memory.py"), str(session.project.resolve()), session.setup],
                 TOOLS[session.setup], SYSTEM_PROMPT + session.rules, session.question["text"],
                 transcript)


def start(claude: Claude, server: list[str], tools: tuple[str, ...], system: str, prompt: str,
          transcript: Path) -> dict[str, Any]:
    """Run a session with only the memory server's tools. `server` is the
    Python script that serves them, and its arguments."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        temp = Path(temp)
        config, system_file, empty = temp / "mcp.json", temp / "system.txt", temp / "empty"
        empty.mkdir()
        config.write_text(json.dumps({"mcpServers": {"memory": {
            "command": sys.executable,
            "args": server,
        }}}), encoding="utf-8")
        system_file.write_text(system, encoding="utf-8")
        command = [
            *claude.command, "-p", "--model", claude.model, "--max-turns", str(claude.max_turns),
            "--system-prompt-file", str(system_file),
            "--restricted", "--tools", "", "--disable-slash-commands",
            "--mcp-config", str(config), "--strict-mcp-config",
            "--allowedTools", ",".join(f"mcp__memory__{t}" for t in tools),
            "--no-session-persistence", "--output-format", "stream-json", "--verbose"]
        # To a file, not a pipe: a pipe could stay open after a timeout, held
        # by something Claude started.
        with open(transcript, "wb") as out, open(temp / "errors.txt", "wb") as errors:
            process = subprocess.Popen(command, cwd=empty, env=clean_environment(),
                                       stdin=subprocess.PIPE, stdout=out, stderr=errors)
            try:
                process.communicate(prompt.encode(), timeout=claude.timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise SessionFailed(f"no answer after {claude.timeout:g} seconds") from None
            except BaseException:
                process.kill()
                raise
        errors = (temp / "errors.txt").read_text(encoding="utf-8", errors="replace")
    return read_transcript(transcript.read_text(encoding="utf-8"), tools, errors)


def read_transcript(text: str, tools: tuple[str, ...], errors: str = "") -> dict[str, Any]:
    events = []
    for line in text.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    start = next((e for e in events if (e.get("type"), e.get("subtype")) == ("system", "init")), None)
    end = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if start is None or end is None:
        raise SessionFailed(f"it stopped early: {(errors or text).strip()[-500:]}")

    servers = {s["name"]: s["status"] for s in start.get("mcp_servers", [])}
    if servers.get("memory") != "connected":
        raise SessionFailed(f"the memory server didn't start: {servers}")
    expected = {f"mcp__memory__{tool}" for tool in tools}
    if set(start["tools"]) != expected:
        raise NotIsolated(f"expected only {sorted(expected)}, but Claude had {sorted(start['tools'])}")

    # Running out of turns is a fair result: every setup has the same limit.
    out_of_turns = end["subtype"] == "error_max_turns"
    if not out_of_turns and (end["is_error"] or end["subtype"] != "success"):
        raise SessionFailed(f"{end['subtype']}: {end.get('result') or end.get('errors') or errors}")

    calls = {block["id"]: block["name"].removeprefix("mcp__memory__")
             for event in events if event.get("type") == "assistant"
             for block in event["message"]["content"] if block["type"] == "tool_use"}
    usage = end["usage"]
    return {
        "reply": "" if out_of_turns else end["result"],
        "out_of_turns": out_of_turns,
        "tool_calls": list(calls.values()),
        "input_tokens": sum(usage.get(k) or 0 for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "output_tokens": usage["output_tokens"],
        "cost_usd": end["total_cost_usd"],
        "seconds": end["duration_ms"] / 1000,
        "model": start["model"],
    }


def digest(*paths: Path) -> str:
    return hashlib.sha256(b"\0".join(
        p.read_bytes().replace(b"\r\n", b"\n") for p in paths)).hexdigest()[:16]


def check_settings(out: Path, settings: dict[str, Any]) -> None:
    """Results in one folder must all come from the same conditions."""
    path = out / "settings.json"
    if not path.exists():
        path.write_text(json.dumps(settings, indent=1) + "\n", encoding="utf-8")
        return
    saved = json.loads(path.read_text(encoding="utf-8"))
    changed = [k for k in settings if saved.get(k) != settings[k]]
    if changed:
        sys.exit(f"{out} has results from other conditions ({', '.join(changed)} changed). "
                 "Use another --out.")


def read_results(out: Path) -> list[dict[str, Any]]:
    path = out / "results.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def run_all(sessions: list[Session], out: Path, jobs: int, ask_one) -> None:
    """Run every session, saving each as it ends."""
    lock, stop = threading.Lock(), threading.Event()
    failures = 0  # In a row.
    problems: list[str] = []
    done = 0

    def one(session: Session) -> None:
        nonlocal failures, done
        if stop.is_set():
            return
        name = "-".join(map(str, session.key))
        try:
            result = ask_one(session, out / "transcripts" / f"{name}.jsonl")
        except SessionFailed as error:
            with lock:
                failures += 1
                problems.append(f"{name}: {error}")
                print(f"FAILED {problems[-1]}", flush=True)
                if failures >= MAX_FAILURES:
                    stop.set()
            return
        except BaseException:
            stop.set()
            raise
        project, number, setup = session.key
        row = {"project": project, "number": number, "setup": setup,
               **{k: session.question[k] for k in ("kind", "depth", "answer")}, **result}
        with lock:
            failures = 0
            done += 1
            with open(out / "results.jsonl", "a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(row) + "\n")
            print(f"{done}/{len(sessions)} {name}: {len(result['tool_calls'])} tool calls, "
                  f"{result['seconds']:.0f}s", flush=True)

    with ThreadPoolExecutor(jobs) as pool:
        futures = [pool.submit(one, session) for session in sessions]
        try:
            for future in futures:
                future.result()
        except BaseException:
            stop.set()
            raise
    if problems:
        sys.exit(f"{len(problems)} failed and weren't saved. Run this again to retry them.")


def main(arguments: list[str] | None = None, claude: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--projects", type=Path, required=True, help="the folder generate.py wrote")
    parser.add_argument("--out", type=Path, required=True, help="where to save the results")
    parser.add_argument("--setups", nargs="+", choices=SETUPS, default=list(SETUPS))
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--max-turns", type=int, default=40)
    parser.add_argument("--timeout", type=float, default=600, help="seconds for each session")
    parser.add_argument("--jobs", type=int, default=2, help="sessions at a time")
    parser.add_argument("--limit", type=int, help="run at most this many sessions now")
    parser.add_argument("--yes", action="store_true", help="really start them")
    args = parser.parse_args(arguments)

    projects = sorted(args.projects.glob("*.json"))
    if not projects:
        sys.exit(f"no projects in {args.projects}; make some with generate.py")
    saved = {(r["project"], r["number"], r["setup"]) for r in read_results(args.out)}
    sessions = [s for s in plan(projects, list(SETUPS))
                if s.setup in args.setups and s.key not in saved]
    left = len(sessions)
    sessions = sessions[:args.limit]
    print(f"{len(projects)} projects, {len(saved)} sessions saved, {left} left. "
          f"This would start {len(sessions)}, with {args.model}.")
    if not args.yes:
        print("Nothing was started. Add --yes to start them: they use your Claude usage.")
        return
    if not sessions:
        return

    claude = claude or find_claude()
    (args.out / "transcripts").mkdir(parents=True, exist_ok=True)
    version = subprocess.run([*claude, "--version"], capture_output=True, text=True, check=True)
    check_settings(args.out, {
        "model": args.model, "max_turns": args.max_turns, "claude": version.stdout.strip(),
        "system_prompt": SYSTEM_PROMPT,
        "memory": digest(HERE / "memory.py", HERE / "graph.py"),
        "projects": {p.stem: digest(p) for p in projects}})
    try:
        run_all(sessions, args.out, args.jobs, lambda session, transcript: ask(
            session, Claude(claude, args.model, args.max_turns, args.timeout), transcript))
    except NotIsolated as error:
        sys.exit(f"Stopped, and nothing from that session was saved: {error}")


if __name__ == "__main__":
    main()
