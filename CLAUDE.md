# Working on finch

An LSM tree storage engine in C++20, and a Python MCP server on top that gives
Claude a history of bugs and git commits. README.md covers the design. PLAN.md
has the decisions behind it: change it when a decision changes.

## Commands

```sh
# C++ tests
cmake -S . -B build
cmake --build build --parallel
ctest --test-dir build --output-on-failure

# With the Python module and server tests too
pip install -r server/requirements.txt
cmake -S . -B build -DLSM_PYTHON=ON

# Only the server tests, once the module is built
FINCH_ENGINE_PATH=build/python python -m pytest -q server/tests

# The container: replaces it and checks that the data survives
python server/check_container.py

# Hosted over HTTPS; and the Helm chart, in a throwaway cluster (needs kind)
python server/check_hosted.py
python server/check_kubernetes.py
```

GitHub also runs the C++ tests with `-DLSM_SANITIZE=address,undefined` and
with `thread`. MSVC can't build with those options.

`server/check_two_sessions.py` starts real Claude sessions, which costs usage.
Run it only when asked.

## Layers

`engine` knows only keys and values. `history` (bugs) and `commits` are built
on it and share `records`. `server/engine_module.cpp` exposes them to Python,
and `server/finch_server.py` turns them into tools. Keep each layer unaware of
the ones above it: the engine must never know what `debug/` means.

## Rules that must hold

- A write is in the log before it is in the skip list, and synced before it is
  reported as saved.
- A log is deleted only once the manifest lists the table holding its data.
- A tombstone is dropped only when no deeper level could hold an older copy of
  its key.
- `debug/` keeps every version. `idx/` and `commit/` keep only the newest.
- A record and its index entries are written in one batch.
- Damaged data is an error, never "missing".
- Claude gets no purge tool and no tool that adds commits. Those are the
  user's.
- The port is published only on 127.0.0.1. The MCP library guards only `/mcp`,
  so any new route has to check for itself, as `/commits` does.
- With tokens on, no request gets in without one, whatever its path. Only
  `GET /health` is open, and it says nothing but whether finch works. A public
  address is refused without tokens.

## Changes

- A bug fix comes with a test that fails without it.
- Changing a file format means changing its format marker or version, and
  thinking about databases that already exist.
- Don't touch the real database (the `finch_data` volume) in tests. Use a
  temporary folder, or another project name with `docker compose -p`.
- To release, set the version in `chart/Chart.yaml` (twice) and
  `server/finch_server.py`, then push a tag like `v1.2.3`.
- finch always runs as one copy. Never make the number of copies a setting.
- Make no speed claims: nothing has been benchmarked.
- Small commits go straight to `main`. Mention an issue as "Part of #N", not
  "Closes #N".
