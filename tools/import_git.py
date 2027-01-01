"""Sends a git repo's commits to the running finch server, for Claude to search.

    python import_git.py [repo folder] [--name NAME] [--url URL]

Sends each commit's hash, date, message and file names: no code, no authors.
Run it again to add the commits made since. It needs only Python and git.

If the server needs a token, put yours in the FINCH_TOKEN environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

# Commits per request, and roughly how many bytes. Each request is saved
# before the next is sent, so an interrupted import carries on from there.
BATCH_COMMITS = 200
BATCH_BYTES = 1024 * 1024


class ImportFailed(Exception):
    pass


def git(folder: str, *args: str, stdin: str = "") -> str:
    try:
        result = subprocess.run(["git", "-C", folder, *args], input=stdin.encode(),
                                capture_output=True)
    except FileNotFoundError:
        raise ImportFailed("git is not installed, or not on the PATH") from None
    if result.returncode != 0:
        raise ImportFailed(result.stderr.decode(errors="replace").strip())
    # Old commits and file names aren't always UTF-8.
    return result.stdout.decode(errors="replace")


def repo_name(folder: str) -> str:
    """The name in the origin's URL, or else the folder's."""
    try:
        source = git(folder, "remote", "get-url", "origin")
    except ImportFailed:
        source = git(folder, "rev-parse", "--show-toplevel")
    name = re.split(r"[/\\:]", source.strip().rstrip("/\\"))[-1].removesuffix(".git")
    # What the server allows in a name.
    return re.sub(r"[^A-Za-z0-9._-]", "-", name)[:100]


def read_commits(folder: str, hashes: list[str]) -> list[dict]:
    stdin = "\n".join(hashes) + "\n"
    log = git(folder, "log", "--no-walk=unsorted", "--stdin", "-z", "--no-show-signature",
              "--encoding=UTF-8", "--format=%H%n%ct%n%B", stdin=stdin)
    commits = []
    for entry in log.split("\0"):
        if entry:
            hash, time, message = entry.split("\n", 2)
            commits.append(dict(hash=hash, time=int(time), message=message.strip(), files=[]))

    # Prints each hash, then its files. A merge has no files of its own.
    names = git(folder, "diff-tree", "--stdin", "--always", "--root", "-r", "--name-only", "-z",
                stdin=stdin).split("\0")
    by_hash = {commit["hash"]: commit for commit in commits}
    files: list[str] = []
    for name in names:
        if name in by_hash:
            files = by_hash[name]["files"]
        elif name:
            files.append(name.replace("\n", " "))
    return commits


def batches(commits: list[dict]):
    batch, size = [], 0
    for commit in commits:
        batch.append(commit)
        size += len(json.dumps(commit))
        if size >= BATCH_BYTES:
            yield batch
            batch, size = [], 0
    if batch:
        yield batch


# Goes straight to the server, even if a proxy is set up for the web.
# Follows no redirects, which would send the token wherever they point.
class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirects())


def post(url: str, body: dict) -> dict:
    headers = {"Content-Type": "application/json"}
    if token := os.environ.get("FINCH_TOKEN"):
        address = urllib.parse.urlsplit(url)
        if address.scheme != "https" and address.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ImportFailed("won't send your token without https, where others could read it")
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, json.dumps(body).encode(), headers)
    try:
        with opener.open(request, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            raise ImportFailed(f"the server refused: {error.read().decode(errors='replace')}") from None
    except OSError as error:
        raise ImportFailed(f"can't reach finch at {url}: {error}\n"
                           "Is it running? Start it with: docker compose up -d") from None


def import_git(folder: str, name: str, url: str) -> tuple[int, int]:
    """Returns how many commits were added, and how many there are."""
    hashes = git(folder, "rev-list", "HEAD").split()
    added = 0
    for start in range(0, len(hashes), BATCH_COMMITS):
        # Only commits it doesn't have: saving one again would rewrite it.
        missing = post(f"{url}/commits/missing", dict(
            repo=name, hashes=hashes[start:start + BATCH_COMMITS]))["missing"]
        if missing:
            for batch in batches(read_commits(folder, missing)):
                added += post(f"{url}/commits", dict(repo=name, commits=batch))["added"]
    return added, len(hashes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", nargs="?", default=".",
                        help="a folder in the repo (default: this one)")
    parser.add_argument("--name", help="what to call the repo (default: from its origin or folder)")
    parser.add_argument("--url", default="http://127.0.0.1:8765", help="default: %(default)s")
    args = parser.parse_args()
    try:
        name = args.name or repo_name(args.folder)
        added, total = import_git(args.folder, name, args.url.rstrip("/"))
    except ImportFailed as error:
        sys.exit(f"import_git: {error}")
    print(f"{name}: added {added} of {total} commits, {total - added} already there")


if __name__ == "__main__":
    main()
