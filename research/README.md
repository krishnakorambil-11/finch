# Research

What finch's design should be, tested rather than guessed. Nothing in `src/` or `server/` depends on this folder.

| Phase | Question | Answer |
|---|---|---|
| [1: causal memory](phase1/PLAN.md) | Does Claude answer better when it can follow recorded causes as a graph, compared with the same causes as text? | [Not in our tests](phase1/results/README.md), though it takes less work. Claude also doesn't yet record causes reliably. So the C++ graph layer is on hold |

Phase 1 is done, except for checking how well Claude records causes from real conversations.

## Layout

- `phase1/`: the phase's plan, data and results. Each phase gets its own folder.
- `causal/`: the code that makes test projects, runs Claude sessions and scores answers. Phases share it.
- `tests/`: tests of that code. They start no Claude sessions, and need `pip install -r server/requirements.txt`:

```sh
python -m pytest -q research/tests
```

- `data/`: working files, not in git.

## Rules for every phase

- Commit the question, limits and analysis alone, before any session runs. Add results below them, and list any change of plan.
- Give an interval for each main result, with projects as the unit. Choose the number of projects from the smallest difference that would change a decision.
- Look for the sweet spot: try one setting at four or more levels, starting from none, and chart score against overhead. Say beforehand how much extra score is worth how many tokens. Count the cost of recording as well as of asking.
- Test the test: include a case with a known difference, and check that it shows up.
- Keep some projects or conversations unopened until the method is final, and use them once.
- Runs use Claude usage, so they are started by hand, never in CI.

The first five came out of phase 1, which didn't follow them all.
