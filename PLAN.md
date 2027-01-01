# LSM storage engine with debug history for Claude

Written 2026-12-16. Target: finished by mid-January 2027 (end of school break).

## What this is

A storage engine built from scratch in C++ as an LSM tree. Claude connects to it through an MCP server and uses it to remember bugs: the error, what was tried, the cause, the fix, and the commits involved. It runs as one Docker container.

**Goals, in order when they conflict:** portfolio, learning, daily use. Losing saved data is a failure under all three.

**Who does what:** Claude writes the code. You direct, review, and can explain each stage before the next one starts.

## Scope

| In v1 | Later, maybe | Never |
|---|---|---|
| LSM engine | Research memory | Clipboard history |
| Debug history and keyword search | Tab archiving | |
| Version history | Terminal history | |
| Git commit import and search | Benchmarks | |
| MCP server | | |
| Docker packaging | | |

With no benchmarks, the README makes no speed claims. It shows correctness instead.

## Architecture

```
Claude session 1 ─┐
Claude session 2 ─┼─ local HTTP ─> one container                    ─> Docker volume
import_git.py   ──┘                (Python MCP server + C++ engine)    (database files)
```

- The engine is a C++ library loaded by the Python server through pybind11.
- The container runs all the time, and its port is published only on 127.0.0.1.
- Only one process may have the database open. A lock file enforces this.
- Everything lives in this one repo: the engine in `src/`, the `lsm` command in `tools/`, and the MCP server in `server/`. The server builds against the engine's source, and changes that touch both land in one commit. The engine could move to its own repo if another program ever needs it.

| We build | Library or standard tool |
|---|---|
| Skip list, WAL, recovery | CRC32C checksums |
| SSTable format, bloom filters | Compression |
| Manifest, leveled merging, version rules | GoogleTest |
| Keyword index | MCP Python library, pybind11 |

## Engine design

### Writing
1. A batch is appended to the WAL with a checksum. Every write in it gets a sequence number.
2. `fsync`. A faster setting skips this, and a power cut can then lose recent writes.
3. The batch is applied to the active skip list.
4. Only then is it reported as saved.

A batch is all or nothing. A record and its index entries always share one batch.

### Flushing
- When the active skip list is full, it becomes read-only, and a second one with its own new WAL takes over.
- The read-only list still answers reads while it is written to a level 0 SSTable in the background.
- Its WAL is deleted only after the SSTable is synced to disk and recorded in the manifest.
- If both lists are full, writes wait.

### Merging
- Level 0 files may overlap in key range. Files within each deeper level may not.
- Level 0 merges into level 1 when it reaches a file limit. Deeper levels merge down when they reach a size limit.
- The manifest lists the live SSTables. Files not listed in it are leftovers from a crash and are removed at startup.
- Where old versions may be dropped, a tombstone goes only when no deeper level could hold an older copy of its key.

### What merging keeps

| Key prefix | Rule |
|---|---|
| `debug/` | Every version |
| `idx/` | Newest only |
| `commit/` | Newest only |
| Anything else | Newest only, unless configured |

These rules are configuration. The engine has no built-in idea of what "debug" means.

### Reading
- Order: active skip list, read-only skip list, level 0 from newest to oldest, then each deeper level.
- Every SSTable at every level has a bloom filter covering full keys and index prefixes, so both lookups and keyword searches can skip files.

### Threads
One writer at a time. Reads run alongside it. Flushing and merging happen in the background.

## Data

**Debug record**, stored at `debug/<id>`:
- Error text, and status (open or fixed)
- What was tried and didn't work
- Cause and fix
- Repo, files, the commit where it appeared (if known), and the commit that fixed it

**Commit**, stored at `commit/<repo>/<hash>`: message, date, and file names. No code.

**Keyword index**, stored at `idx/<type>/<word>/<id>` with an empty value, where type is `debug` or `commit`:
- Words are extracted automatically on save.
- Updating a record also removes index entries for words it no longer contains.
- Very common words are skipped, the number of words per record is capped, and searches return the newest 20 matches by default.
- A multi-word search returns records containing all the words.

## MCP tools

| Group | Tools |
|---|---|
| Debug history | save, update, search, read, past versions, delete, restore |
| Commits | search |
| Engine, read-only | `engine_stats`, `explain_read` |

- `engine_stats`: files and size per level, skip list size, bloom filter hit rates.
- `explain_read`: for one key, which files were checked, which were skipped, and where it was found.

**When Claude saves:** a `CLAUDE.md` rule tells it to search the history when it hits an error, open a record for a real bug, and update it through to the fix. You can also ask for a save at any time.

## Commands only you run

- **`import_git.py`**: run inside a repo, on your computer rather than in the container, so it's a Python script and not part of `lsm`. Sends its commits to the running container. Running it again adds only new ones.
- **`lsm purge <key>`**: permanently erases every version of a record, along with its index entries, from the WAL and SSTables. Run while the container is stopped. Claude has no tool for this.

A normal delete only hides a record, and it can be restored. If a saved error contained an API key, purge the record **and** replace the key.

## Build stages

Each stage ends when its check passes and you can answer its question without looking.

| # | Stage | Check | You can explain |
|---|---|---|---|
| 1 | WAL, skip list, recovery | Random-kill test loses no saved write; a cut-off WAL recovers cleanly | Why does the WAL come before the skip list? |
| 2 | SSTables, flushing, manifest | Kill during a flush loses nothing | When is it safe to delete a WAL? |
| 3 | Leveled merging, bloom filters | Results always match a simple in-memory map under random operations | Why can't a tombstone be dropped right away? |
| 4 | Versions and per-prefix rules | Old `debug/` versions survive merges; old `idx/` ones don't | How do sequence numbers let you read the past? |
| 5 | Debug history, search, purge | A purged string appears in none of the database files | Why must a record and its index share a batch? |
| 6 | MCP server | Two Claude sessions work at once | Why one long-running server? |
| 7 | Docker | Data survives replacing the container | What does the volume hold? |
| 8 | Git import | A second import adds only new commits | Why not give the container your repos? |
| 9 | README and demo | Someone else can run it from the README | The whole write and read path |
| 10 | Safe to host | Without a valid token, no request gets through; with one, Claude connects over HTTPS | Why does a hosted finch need logins when a local one doesn't? |
| 11 | Easy to deploy | One file and no source code starts finch; a restored backup has every bug | What does a backup have to copy, and why not while finch is writing? |
| 12 | Kubernetes | In a real cluster, deleting the pod loses nothing | Why only one copy of finch? |

Rough pace: stages 1-2 in week 1, 3-4 in week 2, 5-7 in week 3, 8-9 and catching up in week 4.

Tests run with address and undefined-behaviour sanitizers from stage 1, and the thread sanitizer once background work arrives in stage 2.

### Hosting (stages 10 to 12)

Added after v1, so that a team can share one finch.

- **Local use stays as it is:** no login, and only this computer can connect.
- **Tokens, not accounts.** Each person or agent has a token that can be cancelled by itself. The server stores only hashes. It refuses to start with a public address and no tokens.
- **HTTPS comes from a proxy** in front of finch, not from finch.
- **Stage 11** adds an image published from GitHub, a health check, backups, and who saved each record.
- **Stage 12** is a Helm chart, tested in a throwaway cluster on GitHub. It is for the portfolio: finch needs only one machine, and a small server costs less.
- **Always one copy.** One process has the database open. More would need copies to agree on the order of writes, which is a different project. So finch is briefly down while it updates.

**If time runs short**, cut git import first, then reading past versions. Stages 1-3, debug history, MCP, and Docker have to ship.

## Done means

1. Random-kill tests never lose a write that was reported as saved.
2. Claude, in a new session, finds a bug that was saved before the container was restarted.
3. `explain_read` shows a real lookup skipping files because of bloom filters.
4. You can explain every stage.

## Risks

- **Reviewing without understanding.** Claude writes faster than you can learn. The stage questions are the brake, so don't skip them.
- **Kill tests aren't power cuts.** Killing a process doesn't test `fsync`. Cut-off and corrupted WAL tests cover part of the gap.
- **Claude forgets to save.** The `CLAUDE.md` rule won't work every time. Adjust its wording after a week of real use.
- **Secrets in error text.** Records can contain keys or tokens, and the database isn't encrypted.
