"""Checks finch as a team would use it: over HTTPS, with a token.

    python server/check_hosted.py

Like check_container.py, it uses its own project, ports and volumes, and
removes them at the end. Caddy makes its own certificate here, since a real one
needs a public address. Everything else is as in compose.hosted.yaml.
"""

import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
NAME = "finch.test"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


HTTP, HTTPS = free_port(), free_port()
URL = f"https://{NAME}:{HTTPS}"

# finch.test is this computer, for this script only.
real_getaddrinfo = socket.getaddrinfo


def getaddrinfo(host, *args, **kwargs):
    return real_getaddrinfo("127.0.0.1" if host in (NAME, NAME.encode()) else host, *args, **kwargs)


socket.getaddrinfo = getaddrinfo


class Hosted:
    def __init__(self, folder):
        made = subprocess.run([sys.executable, ROOT / "server" / "access.py", "alice"],
                              capture_output=True, text=True, check=True).stdout
        self.token = re.search(r"finch_\S+", made)[0]
        (folder / "tokens.txt").write_text(re.search(r"alice [0-9a-f]{64}", made)[0] + "\n")
        self.test_settings = folder / "test.yaml"
        self.test_settings.write_text(f"""
services:
  caddy:
    command: caddy reverse-proxy --from {NAME} --to finch:8765 --internal-certs
    ports: !override ["127.0.0.1:{HTTP}:80", "127.0.0.1:{HTTPS}:443"]
  finch:
    build: {ROOT.as_posix()}
    volumes:
      - {(folder / "tokens.txt").as_posix()}:/run/tokens.txt:ro
""")
        self.certificate = folder / "root.crt"

    def compose(self, *args, check=True):
        result = subprocess.run(
            ["docker", "compose", "-p", "finch-hosted-check", "-f", "compose.hosted.yaml",
             "-f", str(self.test_settings), *args], cwd=ROOT,
            env=dict(os.environ, FINCH_PUBLIC_HOST=NAME),
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if check and result.returncode != 0:
            sys.exit(f"docker compose {' '.join(args)} failed:\n{result.stdout}{result.stderr}")
        return result.stdout + result.stderr

    def up(self):
        self.compose("up", "-d", "--build")
        deadline = time.monotonic() + 30
        while True:
            try:
                self.compose("cp", "caddy:/data/caddy/pki/authorities/local/root.crt",
                             str(self.certificate))
                # Trusting only Caddy's own certificates, and checking the name.
                self.tls = ssl.create_default_context(cafile=str(self.certificate))
                assert self.status("/mcp") == 401
                return
            except (SystemExit, OSError, AssertionError) as error:
                if time.monotonic() > deadline:
                    print(self.compose("logs", check=False))
                    raise AssertionError("it did not start") from error
                time.sleep(0.5)

    def status(self, path, **headers):
        request = urllib.request.Request(URL + path, b"{}", {
            "Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request, timeout=10, context=self.tls) as response:
                return response.status
        except urllib.error.HTTPError as error:
            error.close()
            return error.code

    async def call(self, tool, **arguments):
        headers = {"Authorization": f"Bearer {self.token}"}
        async with httpx2.AsyncClient(headers=headers, verify=self.tls) as http:
            async with Client(streamable_http_client(URL + "/mcp", http_client=http)) as claude:
                result = await claude.call_tool(tool, arguments)
        assert not result.is_error, result
        content = result.structured_content
        return content.get("result", content)


def check(finch):
    finch.up()
    for path in ["/mcp", "/commits", "/"]:
        assert finch.status(path) == 401, path
        assert finch.status(path, Authorization="Bearer wrong") == 401, path
    print("refused over HTTPS without a valid token")

    saved = anyio.run(lambda: finch.call("save_debug", error="segfault in the parrot module"))
    print(f"saved {saved['id']} over HTTPS with a token")

    # Plain http only ever points to https.
    with socket.create_connection((NAME, HTTP), timeout=10) as s:
        s.sendall(f"GET /mcp HTTP/1.1\r\nHost: {NAME}\r\nConnection: close\r\n\r\n".encode())
        answer = s.makefile("rb").read().decode()
    assert re.match(r"HTTP/1.1 30\d ", answer), answer
    assert f"location: https://{NAME}" in answer.lower(), answer
    published = finch.compose("ps", "--format", "{{.Service}} {{.Ports}}")
    assert not re.search(r"^finch .*->", published, re.M), published
    print("plain http is sent to https, and finch has no port of its own")

    os.environ["SSL_CERT_FILE"] = str(finch.certificate)
    os.environ["FINCH_TOKEN"] = finch.token
    sys.path.insert(0, str(ROOT / "tools"))
    import import_git
    added, total = import_git.import_git(str(ROOT), "finch", URL)
    assert added == total > 0
    print(f"imported {added} commits over HTTPS")

    certificate = finch.certificate.read_bytes()
    finch.compose("down")
    finch.up()
    assert finch.certificate.read_bytes() == certificate, "Caddy lost its certificates"
    found = anyio.run(lambda: finch.call("search_debug", query="parrot"))
    assert [r["id"] for r in found] == [saved["id"]], found
    print("the bug and the certificates survived replacing both containers")


with tempfile.TemporaryDirectory() as folder:
    finch = Hosted(Path(folder))
    try:
        check(finch)
        print("PASSED")
    finally:
        finch.compose("down", "-v", check=False)
