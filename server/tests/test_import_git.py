"""tools/import_git.py, run on a real repo against a real server."""

import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from mcp import Client

from test_server import anyio_backend, call, http_server  # noqa: F401

TOOL = Path(__file__).resolve().parents[2] / "tools" / "import_git.py"


class Repo:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        settings = ["user.name=T", "user.email=t@example.com", "commit.gpgsign=false",
                    "core.autocrlf=false"]
        options = [part for s in settings for part in ("-c", s)]
        done = subprocess.run(["git", *options, *args], cwd=self.folder, check=True,
                              capture_output=True, text=True, encoding="utf-8")
        return done.stdout.strip()

    def commit(self, message, *files):
        for file in files:
            path = self.folder / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(message, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "My demo")


def run(repo, server, *args):
    return subprocess.run([sys.executable, str(TOOL), str(repo.folder), "--url", server, *args],
                          capture_output=True, text=True, encoding="utf-8")


def imported(repo, server, *args):
    done = run(repo, server, *args)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.mark.anyio
async def test_a_second_import_adds_only_new_commits(repo, http_server):  # noqa: F811
    first = repo.commit("Add the parrot\n\nIt talks.", "src/parrot.cpp", "docs/a file ü.md")
    repo.commit("Nothing in here")
    # A merge, with a side branch.
    repo.git("checkout", "-q", "-b", "side")
    repo.commit("Teach the parrot", "src/words.cpp")
    repo.git("checkout", "-q", "main")
    repo.commit("Feed the parrot", "src/food.cpp")
    repo.git("merge", "-q", "--no-ff", "-m", "Merge the lessons", "side")

    assert imported(repo, http_server.base) == "My-demo: added 5 of 5 commits, 0 already there"
    async with Client(http_server.url) as claude:
        async def sequence():
            return (await call(claude, "engine_stats"))["last_sequence"]

        before = await sequence()
        assert imported(repo, http_server.base) == "My-demo: added 0 of 5 commits, 5 already there"
        assert await sequence() == before  # It wrote nothing at all.

        repo.commit("Bury the parrot", "src/parrot.cpp")
        assert imported(repo, http_server.base) == "My-demo: added 1 of 6 commits, 5 already there"

        found = await call(claude, "search_commits", query="parrot talks")
        assert [c["hash"] for c in found] == [first]
        assert found[0]["repo"] == "My-demo"
        assert found[0]["message"] == "Add the parrot\n\nIt talks."
        assert found[0]["files"] == ["docs/a file ü.md", "src/parrot.cpp"]
        when = int(repo.git("log", "-1", "--format=%ct", first))
        assert datetime.fromisoformat(found[0]["date"]).timestamp() == when
        merge = await call(claude, "search_commits", query="merge lessons")
        assert [c["files"] for c in merge] == [[]]
        assert len(await call(claude, "search_commits", query="docs")) == 1


def test_names_the_repo(repo, http_server):  # noqa: F811
    repo.commit("One")
    repo.git("remote", "add", "origin", "git@github.com:someone/finch.git")
    assert imported(repo, http_server.base).startswith("finch: added 1 of 1")
    # Known under another name, it is another repo.
    assert imported(repo, http_server.base, "--name", "copy").startswith("copy: added 1 of 1")
    refused = run(repo, http_server.base, "--name", "no/slashes")
    assert refused.returncode == 1 and "not a repo name" in refused.stderr


def test_explains_what_went_wrong(repo):
    nothing_there = "http://127.0.0.1:9"
    assert "HEAD" in run(repo, nothing_there).stderr  # No commits yet.
    repo.commit("One")
    failed = run(repo, nothing_there)
    assert failed.returncode == 1
    assert "Is it running?" in failed.stderr and "Traceback" not in failed.stderr
