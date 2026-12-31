# Research

How should an agent's memory work, to get the most right answers for the least overhead? Tested with finch. Nothing in `src/` or `server/` depends on this folder.

| Phase | Question | Answer |
|---|---|---|
| [1: causal memory](phase1/PLAN.md) | How much detail is worth saving about a bug, given the overhead? | [Everything finch has a field for](phase1/PLAN.md#results): error, fix, cause, failed tries and rejected ideas. The whole conversation cost more and was no better |
| 1, [first test](phase1/GRAPH.md) | Does Claude answer better when it can follow recorded causes as a graph, compared with the same causes as text? | [Not in our tests](phase1/results/README.md), though it takes less work. So the C++ graph layer is on hold |
| 2: finch against Postgres, Redis and a vector database | None: we had no reason to expect a difference | [Dropped](#why-there-is-no-phase-2) |
| [3: shared memory](phase3/HOSTING.md) | How much smarter does each added agent make the others, and from how many does that pay for hosting a shared finch? | [35% fewer tries with 10 agents sharing, and each one adds less after 5](phase3/HOSTING.md#results). At Opus prices and 50 bugs a month each, about 7 agents pay for a $6 server. But no memory at all is still the cheapest |
| 3, [first test](phase3/PLAN.md) | Do agents that share a memory solve repeat bugs with less work than agents with their own? | [Yes, a little less, and they solve more](phase3/PLAN.md#results): 75% against 63% overall. But when a wrong try is cheap, as in this test, no memory at all is the better deal |

The three main graphs, explained in plain words: [how much detail to save](phase1/charts/README.md), and [what each added agent brings and when it pays for hosting](phase3/hosting/charts/README.md).

Phase 1 is done on made-up conversations. Real ones are still to be tested.

## Why there is no phase 2

It would have run the same work on finch, Postgres, Redis and a vector database. A comparison needs a reason to expect a difference, and there wasn't one:

- **The engine was written to learn from and to show**, as [PLAN.md](../PLAN.md) says, not because it should beat other databases at this. For this job alone, SQLite or Postgres would probably do.
- **It isn't about agents.** If two databases return the same records, Claude reads the same text.
- **Its workload is gone.** It was to use the cause-graph questions from phase 1, and the graph wasn't built.

Dropping it is not a claim that finch is as good or as fast as any of them. That is untested. The useful part, whether better search would help, is now a check inside [phase 3](phase3/PLAN.md#does-search-hold-sharing-back).

## Layout

- `phase1/`, `phase3/`: each phase's plan, data, results and graphs.
- `causal/`: the code that makes test projects, runs Claude sessions and scores answers. Phases share it.
- `tests/`: tests of that code. They start no Claude sessions, and need `pip install -r server/requirements.txt`:

```sh
python -m pytest -q research/tests
```

  One test of phase 3 runs finch itself. It is skipped unless `FINCH_FOLDER` names a folder with `finch_server.py` and the built `finch_engine`.

- `data/`: working files, not in git.

## Rules for every phase

- **Start from a hypothesis.** Write down what we expect, why, why it might be wrong, and which result would prove it wrong. If there is no reason to expect a difference, don't run it.
- Commit the question, limits and analysis alone, before any session runs. Add results below them, and list any change of plan.
- Give an interval for each main result, with projects as the unit. Choose the number of projects from the smallest difference that would change a decision.
- Look for the sweet spot: try one setting at four or more levels, starting from none, and chart score against overhead. Say beforehand how much extra score is worth how many tokens. Count the cost of recording as well as of asking.
- Test the test: include a case with a known difference, and check that it shows up.
- Keep some projects or conversations unopened until the method is final, and use them once.
- Runs use Claude usage, so they are started by hand, never in CI.

The first came from dropping phase 2, and the next five from phase 1, which didn't follow them all.
