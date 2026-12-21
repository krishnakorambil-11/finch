"""Stage 6's check: two Claude sessions use one finch server at once.

Starts the server on an empty database, then runs two Claude Code sessions
side by side, twice:

  1. Each saves a different bug, then searches for it.
  2. Each searches for the bug the other one saved.

It passes if both bugs were saved and each session found the other's. It
needs the Claude Code command (`claude`) signed in, and uses a little of
its usage, so it is run by hand rather than in CI:

    FINCH_ENGINE_PATH=<build>/python python server/check_two_sessions.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SERVER = Path(__file__).resolve().parent / "finch_server.py"
TOOLS = ["mcp__finch__save_debug", "mcp__finch__search_debug", "mcp__finch__read_debug"]
BUGS = {
    "one": ("segfault in the flush thread on shutdown", "segfault flush"),
    "two": ("timeout reading the manifest after a crash", "manifest timeout"),
}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(folder: Path, port: int, log: Path) -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=os.environ["FINCH_ENGINE_PATH"])
    with open(log, "wb") as out:
        process = subprocess.Popen(
            [sys.executable, str(SERVER), "--data", str(folder), "--port", str(port)],
            env=env, stdout=out, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 30
    while True:
        if process.poll() is not None:
            sys.exit("the server stopped:\n" + log.read_text())
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return process
        except OSError:
            if time.monotonic() > deadline:
                sys.exit("the server did not start")
            time.sleep(0.2)


def ask_claude(prompt: str, config: Path) -> str:
    claude = shutil.which("claude")
    if claude is None:
        sys.exit("the claude command was not found")
    result = subprocess.run(
        [claude, "-p", prompt, "--mcp-config", str(config), "--strict-mcp-config",
         "--allowedTools", ",".join(TOOLS), "--model", "haiku",
         "--output-format", "json"],
        capture_output=True, text=True, encoding="utf-8", timeout=300)
    if result.returncode != 0:
        sys.exit(f"claude failed:\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)["result"].strip()


def both(prompts: dict[str, str], config: Path) -> dict[str, str]:
    """Run the sessions at the same time; return each one's reply."""
    with ThreadPoolExecutor(len(prompts)) as pool:
        futures = {name: pool.submit(ask_claude, p, config) for name, p in prompts.items()}
        return {name: future.result() for name, future in futures.items()}


def main() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        temp = Path(temp)
        port = free_port()
        config = temp / "mcp.json"
        config.write_text(json.dumps({"mcpServers": {"finch": {
            "type": "http", "url": f"http://127.0.0.1:{port}/mcp"}}}))
        server = start_server(temp / "db", port, temp / "server.log")
        try:
            print("1. Both sessions save a bug at once...")
            saved = both({name: (
                f'Use the finch tools. Save a debug record with error "{error}" '
                f'and status "open". Then search finch for "{query}". Reply with '
                "only the id of the record you saved, nothing else.")
                for name, (error, query) in BUGS.items()}, config)
            for name, reply in saved.items():
                print(f"   session {name} saved {reply!r}")

            print("2. Each searches for the other's bug, at once...")
            other = {"one": "two", "two": "one"}
            found = both({name: (
                f'Use the finch tools. Search finch for "{BUGS[other[name]][1]}". '
                "Reply with only the ids found, comma separated, or NONE.")
                for name in BUGS}, config)
            for name, reply in found.items():
                print(f"   session {name} found {reply!r}")
        finally:
            server.kill()
            server.wait()

        failures = []
        for name in BUGS:
            id = saved[name]
            if not (id.isdigit() and len(id) == 8):
                failures.append(f"session {name} didn't reply with an id: {saved[name]!r}")
            elif id not in found[other[name]]:
                failures.append(f"session {other[name]} didn't find {name}'s bug {id}")
        if saved["one"] == saved["two"]:
            failures.append("both sessions got the same id")
        log = (temp / "server.log").read_text(errors="replace")
        if "Traceback" in log:
            failures.append("the server logged an error:\n" + log)
        if failures:
            sys.exit("FAILED\n" + "\n".join(failures))
        print("PASSED: two sessions shared one server, and each saw the other's bug.")


if __name__ == "__main__":
    main()
