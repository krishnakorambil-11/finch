"""Checks that saved bugs survive replacing the container.

    python server/check_container.py

Needs Docker and the packages in requirements.txt. It builds the image, then
uses its own project, port and volume, so it never touches your real database,
and removes them at the end.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import anyio
from mcp import Client

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "finch-check"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = free_port()
BACKUPS = tempfile.TemporaryDirectory()


def compose(*args, check=True):
    result = subprocess.run(
        ["docker", "compose", "-p", PROJECT, *args], cwd=ROOT,
        env=dict(os.environ, FINCH_PORT=str(PORT), FINCH_BACKUPS=BACKUPS.name),
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        sys.exit(f"docker compose {' '.join(args)} failed:\n{result.stdout}{result.stderr}")
    return result.stdout + result.stderr


async def call(tool, **arguments):
    """Calls one tool, waiting for a container that is still starting."""
    deadline = time.monotonic() + 30
    while True:
        try:
            async with Client(f"http://127.0.0.1:{PORT}/mcp") as client:
                result = await client.call_tool(tool, arguments)
            break
        except Exception:
            if time.monotonic() > deadline:
                print(compose("logs", check=False))
                raise
            time.sleep(0.3)
    assert not result.is_error, result
    content = result.structured_content
    return content.get("result", content)


def network_address():
    """This computer's address on its network, or None if it has none."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            # Picks a route; for UDP nothing is sent.
            s.connect(("192.0.2.1", 9))
        except OSError:
            return None
        return s.getsockname()[0]


async def check():
    compose("up", "-d", "--build")
    first = compose("ps", "-q").strip()
    saved = await call("save_debug", error="segfault in the parrot module",
                       cause="freed twice")
    print(f"saved {saved['id']} in container {first[:12]}")

    address = network_address()
    if address and not address.startswith("127."):
        with socket.socket() as s:
            s.settimeout(3)
            assert s.connect_ex((address, PORT)) != 0, f"reachable at {address}"
        print("not reachable through this computer's network address")
    else:
        print("no network address, so didn't check that the port is private")

    compose("up", "-d", "--wait", "--wait-timeout", "30")  # Fails unless it turns healthy.
    print("Docker says it is healthy")

    user = compose("exec", "-T", "finch", "id", "-u").strip()
    assert user != "0", "the server runs as root"

    compose("down")
    assert compose("ps", "-aq").strip() == "", "the container is still there"
    compose("up", "-d")
    second = compose("ps", "-q").strip()
    assert second != first

    found = await call("search_debug", query="parrot segfault")
    assert [r["id"] for r in found] == [saved["id"]], found
    record = await call("read_debug", id=saved["id"])
    assert record["cause"] == "freed twice", record
    print(f"found it in container {second[:12]}")

    # The backup steps in compose.yaml.
    assert "Stop finch first" in compose("run", "--rm", "-T", "backup", "save", check=False)
    await call("update_debug", id=saved["id"], fix="freed it once")
    versions = await call("read_debug_versions", id=saved["id"])
    compose("stop")
    compose("run", "--rm", "-T", "backup", "save")
    [backup] = os.listdir(BACKUPS.name)
    refused = compose("run", "--rm", "-T", "backup", "restore", backup, check=False)
    assert "already a database" in refused, refused
    compose("down", "-v")
    compose("run", "--rm", "-T", "backup", "restore", backup)
    compose("up", "-d")
    assert await call("read_debug_versions", id=saved["id"]) == versions
    assert len(versions) == 2
    await call("save_debug", error="saved after restoring")
    print(f"restored every version from {backup} after deleting the volume")

    # The purge steps in compose.yaml.
    refused = compose("run", "--rm", "-T", "finch", "lsm", "purge", "/data",
                      saved["id"], check=False)
    assert "already open" in refused, refused
    compose("stop")
    compose("run", "--rm", "-T", "finch", "lsm", "purge", "/data", saved["id"])
    compose("start")
    assert await call("search_debug", query="parrot") == []
    print("purged it with the server stopped")


try:
    anyio.run(check)
    print("PASSED")
finally:
    compose("down", "-v", check=False)
    BACKUPS.cleanup()
