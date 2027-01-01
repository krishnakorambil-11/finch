"""Hosting finch for others: tokens and the public address."""

import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from functools import cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from test_import_git import Repo, run
from test_server import RunningServer, anyio_backend, call  # noqa: F401

import access

ACCESS = Path(access.__file__)


@cache  # Starting Python for each takes seconds.
def new_token(name):
    """A token and its line, as the user gets them."""
    output = subprocess.run([sys.executable, str(ACCESS), name], check=True,
                            capture_output=True, text=True).stdout
    return re.search(r"finch_\S+", output)[0], re.search(rf"{name} [0-9a-f]{{64}}", output)[0]


@pytest.fixture
def hosted(tmp_path):
    alice, alice_line = new_token("alice")
    bob, bob_line = new_token("bob")
    tokens = tmp_path / "tokens.txt"
    tokens.write_text(f"# The team\n{alice_line}\n\n{bob_line}\n")
    server = RunningServer(tmp_path / "db", "0.0.0.0", [
        "--tokens", str(tokens), "--public-host", "finch.example.com"])
    server.token, server.bob = alice, bob
    server.hash = alice_line.split()[1]
    try:
        yield server
    finally:
        server.kill()


def status(server, path, method="POST", **headers):
    headers = {"Content-Type": "application/json", **headers}
    request = urllib.request.Request(server.base + path, b"{}" if method == "POST" else None,
                                     headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        error.close()
        return error.code


def test_refuses_everything_without_a_token(hosted):
    wrong = [None, "", "Bearer", "Bearer ", "Bearer wrong", hosted.token, f"Basic {hosted.token}",
             f"Bearer {hosted.token}x", f"Bearer {hosted.hash}", "Bearer alice"]
    for path in ["/mcp", "/commits", "/commits/missing", "/", "/added/later"]:
        for method in ["GET", "POST", "DELETE"]:
            assert status(hosted, path, method) == 401, (method, path)
    for value in wrong[1:]:
        assert status(hosted, "/commits", Authorization=value) == 401, value
    # With a token, the same requests are answered: as nonsense, or not found.
    good = f"Bearer {hosted.token}"
    assert status(hosted, "/commits", Authorization=good) == 400
    assert status(hosted, "/added/later", Authorization=good) == 404


def test_only_the_health_check_is_open(hosted):
    # Under whatever name the checker uses.
    assert status(hosted, "/health", "GET", Host="10.1.2.3:8765") == 200
    with urllib.request.urlopen(hosted.base + "/health", timeout=10) as response:
        assert json.load(response) == {"status": "ok"}
    for method, path in [("POST", "/health"), ("GET", "/health/"), ("GET", "/health/../mcp"),
                         ("GET", "//health"), ("GET", "/Health")]:
        assert status(hosted, path, method) == 401, (method, path)


def test_only_the_public_address_is_added(hosted):
    good = {"Authorization": f"Bearer {hosted.token}"}
    for path in ["/mcp", "/commits"]:
        answered = {"/mcp": 406, "/commits": 400}[path]
        assert status(hosted, path, Host="finch.example.com", **good) == answered
        assert status(hosted, path, Host="finch.example.com",
                      Origin="https://finch.example.com", **good) == answered
        assert status(hosted, path, Host="evil.example", **good) == 421
        assert status(hosted, path, Host="finch.example.com",
                      Origin="https://evil.example", **good) == 403


@asynccontextmanager
async def connect(server, token):
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
        async with Client(streamable_http_client(server.url, http_client=http)) as claude:
            yield claude


@pytest.mark.anyio
async def test_records_who_saved_each_version(hosted):
    async with connect(hosted, hosted.token) as alice, connect(hosted, hosted.bob) as bob:
        id = (await call(alice, "save_debug", error="shared bug"))["id"]
        assert (await call(bob, "read_debug", id=id))["saved_by"] == "alice"
        assert (await call(bob, "update_debug", id=id, fix="done"))["saved_by"] == "bob"
        versions = await call(alice, "read_debug_versions", id=id)
        assert [v["record"]["saved_by"] for v in versions] == ["bob", "alice"]
        # Nobody can sign as someone else.
        await bob.call_tool("update_debug", {"id": id, "notes": "x", "saved_by": "alice"})
        assert (await call(bob, "read_debug", id=id))["saved_by"] == "bob"
        for tool in (await bob.list_tools()).tools:
            assert not {"context", "saved_by"} & set(tool.input_schema["properties"]), tool.name
        # Deletes and restores are in the server's log.
        await call(bob, "delete_debug", id=id)
        await call(alice, "restore_debug", id=id, sequence=versions[1]["sequence"])
    log = hosted.log.read_text()
    assert f"bob deleted bug {id}" in log and f"alice restored bug {id}" in log


@pytest.mark.anyio
async def test_claude_connects_with_a_token(hosted):
    async with connect(hosted, hosted.token) as claude:
        id = (await call(claude, "save_debug", error="shared bug"))["id"]
        assert (await call(claude, "read_debug", id=id))["error"] == "shared bug"
    # Nothing secret ends up in the server's log.
    assert hosted.token not in hosted.log.read_text()


def test_imports_commits_with_a_token(hosted, tmp_path, monkeypatch):
    repo = Repo(tmp_path / "demo")
    repo.commit("One")
    monkeypatch.delenv("FINCH_TOKEN", raising=False)
    refused = run(repo, hosted.base)
    assert refused.returncode == 1 and "needs a valid token" in refused.stderr
    monkeypatch.setenv("FINCH_TOKEN", hosted.token)
    assert "added 1 of 1" in run(repo, hosted.base).stdout
    # Never readable on the way.
    unsafe = run(repo, "http://finch.example.com")
    assert unsafe.returncode == 1 and "without https" in unsafe.stderr


def test_import_does_not_pass_the_token_on(tmp_path, monkeypatch):
    repo = Repo(tmp_path / "demo")
    repo.commit("One")
    seen = []

    class Redirect(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def do_GET(self):
            seen.append(self.path)
            self.send_error(404)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Redirect) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv("FINCH_TOKEN", "finch_secret")
        done = run(repo, f"http://127.0.0.1:{server.server_port}")
        server.shutdown()
    assert done.returncode == 1 and "finch_secret" not in done.stderr
    assert seen == ["/commits/missing"]


def start(tmp_path, *options):
    """Starts a server that should refuse to, and returns what it says."""
    done = subprocess.run(
        [sys.executable, str(ACCESS.with_name("finch_server.py")), "--data", str(tmp_path / "db"),
         "--port", "0", *options], capture_output=True, text=True, timeout=30,
        env=dict(os.environ, PYTHONPATH=os.environ["FINCH_ENGINE_PATH"]))
    assert done.returncode != 0
    return done.stderr


def test_does_not_start_when_unsafe(tmp_path):
    assert "needs --tokens" in start(tmp_path, "--public-host", "finch.example.com")
    assert "can't read the tokens" in start(tmp_path, "--tokens", str(tmp_path / "missing"))
    (tmp_path / "folder").mkdir()
    assert "is a folder" in start(tmp_path, "--tokens", str(tmp_path / "folder"))
    assert not (tmp_path / "db").exists()


def test_reads_the_tokens_file_strictly(tmp_path):
    file = tmp_path / "tokens.txt"
    token, line = new_token("alice")
    file.write_text(line)
    assert access.read_tokens(file) == {access.hash_token(token): "alice"}
    for text, why in [("", "no tokens"), ("# alice\n", "no tokens"), (f"alice {token}", "line 1"),
                      (f"{line}\nbob", "line 2"), (f"{line}\n{line}", "already listed"),
                      (f"{line}\nbob {line.split()[1]}", "already listed")]:
        file.write_text(text)
        with pytest.raises(access.AccessError, match=why) as error:
            access.read_tokens(file)
        assert token not in str(error.value)


@pytest.mark.parametrize("host", ["https://finch.example.com", "finch.example.com/mcp", "*", "a b", "-a"])
def test_rejects_a_bad_public_host(host):
    with pytest.raises(access.AccessError, match="not a host name"):
        access.allowed_addresses(host)
