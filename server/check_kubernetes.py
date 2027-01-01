"""Checks the Helm chart in a real, throwaway Kubernetes cluster.

    python server/check_kubernetes.py

Needs Docker, kind, kubectl and helm. It makes its own cluster, never uses one
you already have, and deletes it at the end.
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
CLUSTER = "finch-check"
TEMP = tempfile.TemporaryDirectory()
FOLDER = Path(TEMP.name)
# A settings file of its own, so that no other cluster can be touched.
ENV = dict(os.environ, KUBECONFIG=str(FOLDER / "kubeconfig"))


def run(*args, check=True):
    done = subprocess.run(args, cwd=ROOT, env=ENV, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if check and done.returncode != 0:
        raise AssertionError(f"{' '.join(args)} failed:\n{done.stdout}{done.stderr}")
    return done.stdout + done.stderr


def make_token(name):
    made = subprocess.run([sys.executable, ROOT / "server" / "access.py", name],
                          capture_output=True, text=True, check=True).stdout
    return re.search(r"finch_\S+", made)[0], re.search(rf"{name} [0-9a-f]{{64}}", made)[0]


def deploy(line):
    (FOLDER / "tokens.txt").write_text(line + "\n")
    run("helm", "upgrade", "--install", "finch", "chart", "--set", "image.repository=finch",
        "--set", "image.tag=check", "--set-file", f"tokens={FOLDER / 'tokens.txt'}",
        "--wait", "--timeout", "120s")
    ready()


def ready():
    run("kubectl", "rollout", "status", "statefulset/finch", "--timeout=120s")


@contextmanager
def reach_finch():
    """finch's address, through kubectl, for as long as this is open."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    forward = subprocess.Popen(["kubectl", "port-forward", "service/finch", f"{port}:8765"],
                               env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5).close()
                break
            except OSError:
                assert time.monotonic() < deadline, "can't reach finch"
                time.sleep(0.2)
        yield f"http://127.0.0.1:{port}"
    finally:
        forward.terminate()
        forward.wait()


def status(token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with reach_finch() as url:
        try:
            urllib.request.urlopen(urllib.request.Request(url + "/mcp", b"{}", headers), timeout=10)
        except urllib.error.HTTPError as error:
            error.close()
            return error.code


def call(token, tool, **arguments):
    async def ask(url):
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client(url + "/mcp", http_client=http)) as claude:
                return await claude.call_tool(tool, arguments)

    with reach_finch() as url:
        result = anyio.run(ask, url)
    assert not result.is_error, result
    content = result.structured_content
    return content.get("result", content)


def check():
    refused = run("helm", "template", "finch", "chart", check=False)
    assert "finch needs tokens" in refused, refused
    refused = run("helm", "template", "finch", "chart", "--set", "tokens=x,ingress.enabled=true,"
                  "publicHost=finch.example.com", check=False)
    assert "ingress needs tlsSecret" in refused, refused
    print("won't install without tokens, or open to the internet without https")

    (alice, alice_line), (bob, bob_line) = make_token("alice"), make_token("bob")
    deploy(alice_line)
    assert status() == 401
    bug = call(alice, "save_debug", error="segfault in the parrot module")["id"]
    print(f"saved {bug} in the cluster, with a token")

    pod = "jsonpath={.metadata.uid}"
    first = run("kubectl", "get", "pod", "finch-0", "-o", pod)
    run("kubectl", "delete", "pod", "finch-0")
    ready()
    assert run("kubectl", "get", "pod", "finch-0", "-o", pod) != first
    assert call(alice, "read_debug", id=bug)["saved_by"] == "alice"
    print("found it after deleting the pod")

    deploy(bob_line)
    assert status(alice) == 401
    assert call(bob, "read_debug", id=bug)["id"] == bug
    print("changing the tokens let bob in and shut alice out")

    # Freeze finch: the health check should notice, and Kubernetes restart it.
    # Checking more often than the chart does only saves minutes of waiting.
    run("kubectl", "patch", "statefulset", "finch", "--type=json", "-p", json.dumps([
        {"op": "replace", "path": "/spec/template/spec/containers/0/livenessProbe/periodSeconds",
         "value": 3},
        {"op": "add", "path": "/spec/template/spec/terminationGracePeriodSeconds", "value": 3}]))
    ready()
    node = f"{CLUSTER}-control-plane"
    run("docker", "exec", node, "pkill", "-STOP", "-f", "finch_server.py")
    deadline = time.monotonic() + 240
    while run("kubectl", "get", "pod", "finch-0", "-o",
              "jsonpath={.status.containerStatuses[0].restartCount}") == "0":
        assert time.monotonic() < deadline, "a frozen finch wasn't restarted"
        time.sleep(3)
    ready()
    run("kubectl", "wait", "pod/finch-0", "--for=condition=Ready", "--timeout=120s")
    assert call(bob, "read_debug", id=bug)["id"] == bug
    print("Kubernetes restarted finch when it froze")

    run("helm", "uninstall", "finch", "--wait")
    deploy(bob_line)
    assert call(bob, "read_debug", id=bug)["id"] == bug
    print("found it after uninstalling and installing again")


try:
    run("docker", "build", "-t", "finch:check", ".")
    run("kind", "create", "cluster", "--name", CLUSTER, "--wait", "120s")
    run("kind", "load", "docker-image", "finch:check", "--name", CLUSTER)
    try:
        check()
    except BaseException:
        print(run("kubectl", "describe", "pods", check=False))
        print(run("kubectl", "logs", "finch-0", check=False))
        raise
    print("PASSED")
finally:
    run("kind", "delete", "cluster", "--name", CLUSTER, check=False)
    TEMP.cleanup()
