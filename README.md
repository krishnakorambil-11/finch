# finch

[![tests](https://github.com/krishnakorambil-11/finch/actions/workflows/tests.yml/badge.svg)](https://github.com/krishnakorambil-11/finch/actions/workflows/tests.yml)

finch gives Claude a memory of the bugs you have fixed. When you hit an error, Claude searches the history first: the same bug may have been solved months ago, in another project.

It stores everything in a database engine written from scratch in C++ as an LSM tree, the design behind LevelDB and RocksDB. Claude connects to it through an MCP server, and it all runs in one Docker container on your computer.

It remembers two things:

- **Bugs.** The error, what was tried, the cause, the fix, and the commits involved. Every version of a record is kept, so any change or delete can be undone.
- **Git commits** you import. Their messages, dates and file names, but no code.

**Research:** does a memory like this actually help Claude? I tested how much detail is worth saving about a bug, and what happens when several agents share one finch. The results and graphs are in the [`research` folder on the `causal-memory-plan` branch](https://github.com/krishnakorambil-11/finch/tree/causal-memory-plan/research).

## Example

Suppose this bug was saved a while ago, and the container has been replaced since. In a new session, without mentioning finch:

> **You:** On Windows my Python test kills a server process and then opens its database, and it fails with "the database is already open" even though I killed it. What's going on?

Claude calls `search_debug("database already open")`, then `read_debug("00000002")`:

> **Claude:** This matches a bug already in your finch history (record `00000002`, status fixed). [...] On Windows, a venv's `python.exe` is often just a launcher that starts the real Python interpreter as a child process. When you kill the launcher, the call returns before the child has exited. The child still holds the database file lock for a moment [...]

## Setup

You need [Docker](https://docs.docker.com/get-started/get-docker/), git and [Claude Code](https://code.claude.com/docs).

**1. Start finch.**

```sh
git clone https://github.com/krishnakorambil-11/finch.git
cd finch
docker compose up -d
```

This downloads a ready-made image. To build it from the source code instead, add `--build`.

**2. Connect Claude Code**, for all your projects:

```sh
claude mcp add --transport http --scope user finch http://127.0.0.1:8765/mcp
```

`claude mcp list` should now show finch as connected. Sessions that were already open need restarting.

**3. Tell Claude when to use it.** Without this, Claude tends to answer from general knowledge instead of searching. Add it to `~/.claude/CLAUDE.md`:

```markdown
# finch: the debug history

The finch MCP server keeps a history of bugs from all my projects.

- When I report an error, or you hit one, call `search_debug` before you
  explain or fix it, even if you think you know the answer. Use two or three
  distinctive words from the error; if nothing comes back, try fewer or others.
  If a saved bug matches, open it with `read_debug` for the cause and what
  was tried, and say so. Skip this only for typos and the like.
- For a real bug, save it with `save_debug` once you know the error. Skip
  typos and other slips fixed in a minute.
- Update the same record with `update_debug` as you go: what you tried that
  didn't work, ideas we turned down and why, the cause, the fix, and the
  commit that fixed it. Then set its status to fixed.
- Never save passwords, API keys, tokens or personal data. Replace them with
  `<removed>` in error text.
- If finch isn't running, mention it once and carry on without it.
```

**4. Import commits** (optional, needs Python 3.9 or later). Run this for each repo you want to search, and again whenever you want to add newer commits:

```sh
python tools/import_git.py path/to/repo
```

## Hosting it for a team

Skip this if only you use finch: the setup above needs no login.

You need a server with Docker, and a name such as `finch.example.com` that points to it, with ports 80 and 443 open. [Caddy](https://caddyserver.com) runs in front of finch and gets the HTTPS certificate by itself.

**1. On the server**, get one file, and say what the server's name is:

```sh
curl -LO https://raw.githubusercontent.com/krishnakorambil-11/finch/main/compose.hosted.yaml
echo "FINCH_PUBLIC_HOST=finch.example.com" > .env
```

**2. Make a token for each person or agent.** This prints the token to give them, and a line to put in a file called `tokens.txt`. The file holds only a hash, which can't be turned back into the token.

```sh
docker run --rm ghcr.io/krishnakorambil-11/finch:1 python access.py alice
```

**3. Start it:**

```sh
docker compose -f compose.hosted.yaml up -d
```

If it doesn't answer, `docker compose -f compose.hosted.yaml logs` says why.

**4. On each person's computer**, connect with their own token, then follow step 3 of the setup above:

```sh
claude mcp add --transport http --scope user finch https://finch.example.com/mcp --header "Authorization: Bearer THEIR_TOKEN"
```

To import commits, put the token in the `FINCH_TOKEN` environment variable and add `--url https://finch.example.com`.

To cancel or add a token, change `tokens.txt` and run `docker compose -f compose.hosted.yaml restart finch`. Everyone with a token can read, change and delete every record. Deletes can be undone. Each version of a record says whose token saved it, and the server's log says who deleted or restored one.

### On Kubernetes

A small server is cheaper and does the same job, since finch always runs as one copy. But if you already have a cluster, there is a Helm chart. Make `tokens.txt` as in step 2 above, then:

```sh
helm install finch oci://ghcr.io/krishnakorambil-11/charts/finch --set-file tokens=tokens.txt
```

That can only be reached with `kubectl port-forward service/finch 8765`. For agents inside the cluster, add `--set publicHost=finch`, or whatever name they use for it. To open it to others, you need an ingress controller and a TLS secret:

```sh
helm upgrade finch oci://ghcr.io/krishnakorambil-11/charts/finch --set-file tokens=tokens.txt \
  --set publicHost=finch.example.com \
  --set ingress.enabled=true,ingress.className=nginx,ingress.tlsSecret=finch-tls
```

- finch is down for a few seconds while it updates, because two copies can't share the database.
- `helm uninstall` keeps the database.
- For backups, use your cluster's volume snapshots while finch is scaled to 0.

The other settings are in [`values.yaml`](chart/values.yaml).

## Rules

**What Claude can do**

| | Tools |
|---|---|
| Bugs | `save_debug`, `update_debug`, `search_debug`, `read_debug`, `read_debug_versions`, `delete_debug`, `restore_debug` |
| Commits | `search_commits` |
| The engine, read-only | `engine_stats`, `explain_read` |

**What only you can do**

- **Purge a record for good.** Claude's delete only hides a record, and can be undone. Purging erases every version of it from every file, and works only while the server is stopped:

  ```sh
  docker compose stop
  docker compose run --rm finch lsm purge /data 00000001
  docker compose start
  ```

  In Git Bash on Windows, write `//data`, because it turns `/data` into a Windows path.

- **Back up and restore.** This copies the whole database to one file in a `backups` folder. finch has to be stopped meanwhile, so the copy is always complete:

  ```sh
  docker compose stop
  docker compose run --rm backup save
  docker compose start
  ```

  `docker compose run --rm backup restore <file>` turns it back into a database. It works only on an empty volume, so it can't overwrite anything. A backup holds every record, including any you purge later, so keep it safe.

- **Import commits.** The container has no access to your repos. The script runs on your computer and sends only what finch needs.

**Your data**

- It lives in a Docker volume, so it survives restarting, replacing or rebuilding the container. `docker compose down` keeps it. **`docker compose down -v` deletes it.**
- The port is open only to your own computer, and requests coming from websites are refused. There is no password, so any program on your computer can connect. Hosting it for a team is different: see above.
- The database isn't encrypted. If a secret ends up in a record, purge the record and replace the secret.

## Design

```
Claude session 1 ─┐
Claude session 2 ─┼─ local HTTP ─> container                      ─> Docker volume
import_git.py    ─┘                (Python server + C++ engine)      (database files)
```

Only one process can have the database open, so one long-running server holds it and every Claude session shares that server. The C++ engine is loaded into the Python server as a module, using pybind11.

### Writing

```
write ─> log on disk (WAL) ─> skip list in memory ─> level 0 ─> level 1 ─> ... ─> level 6
                                               flush        merge      merge
```

1. A write goes to the **write-ahead log** first and is synced to disk. Only then is it reported as saved.
2. It then goes into a **skip list**, a sorted list in memory. After a crash, the log is replayed to rebuild it.
3. At about 4 MB, the skip list is saved in the background as a **sorted table** (SSTable), while a second one takes new writes. Its log is deleted only once the **manifest**, the list of tables in use, includes the new table.
4. Tables are **merged** down through levels. Level 0 merges once it has 4 tables, level 1 once it passes 10 MB, and each level below holds ten times more than the one above. Merging drops versions nobody needs any more.

A record and its search index are written in one batch, so a crash can never leave one without the other.

### Reading

A read checks the newest data first and stops at the first match: the skip lists, then level 0 from newest to oldest, then each deeper level. Most tables are skipped without being read:

- by **key range**, when the key falls outside what the table holds;
- by **bloom filter**, a small summary kept in memory that answers "definitely not here" or "maybe here". It is wrong about 1% of the time, and only ever in the "maybe" direction.

`explain_read` shows this for a real record. Here is one looked up in a test database of about 29 MB:

> Looked in 9 places, skipped 4 table(s) by key range, skipped 3 by bloom filter, found it in table 17 (level 1), never had to open 3 older table(s).

### Versions

Every write gets a **sequence number**, one higher than the last, so a read can ask for a key as it was at any point. A delete is a write too: it adds a marker, which can go only once no deeper level could hold an older copy of the key.

What merging keeps depends on how the key starts:

| Key | Holds | Merging keeps |
|---|---|---|
| `debug/<id>` | a bug | every version |
| `commit/<repo>/<hash>` | a commit | the newest version |
| `idx/debug/<word>/<id>` | search index for bugs | the newest version |
| `idx/commit/<word>/<time>/<repo>/<hash>` | search index for commits | the newest version |

### Searching

Search is by keyword. Saving a record adds an index key for each word in it, up to 200, leaving out very common ones. A search finds records that contain every word given, newest first. Words match whole, so "flush" doesn't find "flushing".

## Tests

They run on GitHub on every push.

| Test | What it checks |
|---|---|
| Random kills | The engine is killed at random moments 60 times, often partway through a flush. Every write it reported as saved must still be there. |
| Model | Thousands of random operations must give the same results as a simple in-memory map. |
| Damaged files | A log cut off by a crash recovers. Damage anywhere else is reported and never read as "missing". |
| Purge | A purged string appears in none of the database files. |
| Sanitizers | The C++ tests run again with checks for memory errors, undefined behaviour and thread races. |
| Server | Every tool is called the way Claude calls it, including over HTTP with two sessions at once. |
| Import | A second import of a real git repo adds only the new commits. |
| Container | A bug is saved, the container is replaced, and the bug is still there. |
| Backup | Every version of every record comes back. A backup with even one bit changed is refused. |
| Kubernetes | In a real cluster, a bug survives deleting the pod and uninstalling the chart. A frozen finch is restarted. |
| Hosting | Over real HTTPS, requests without a valid token are refused and ones with a token work. |

To run the C++ tests you need CMake, a C++20 compiler and Python:

```sh
cmake -S . -B build
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

For the container check, which uses its own database and leaves yours alone:

```sh
pip install -r server/requirements.txt
python server/check_container.py
```

## Limits

- The kill tests cover the program dying, not the power going out.
- Speed hasn't been measured, so finch makes no claims about it.
- Claude won't always remember to search or save. You can always ask it to.

## Where things are

| Folder | |
|---|---|
| [`src/`](src) | The engine, and the bug and commit history on top of it (C++) |
| [`server/`](server) | The MCP server (Python), and the module that connects it to the engine |
| [`tools/`](tools) | `lsm`, for purging, and `import_git.py` |
| [`tests/`](tests) | Tests for the engine |
| [`chart/`](chart) | The Helm chart |
| [`PLAN.md`](PLAN.md) | The decisions made before building, and the stages |
