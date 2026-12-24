# Research phase 1: causal memory

**Status, 2026-12-24:** done, except for the check on real conversations. [The results](results/README.md): a graph doesn't give better answers than the same causes as text, and Claude doesn't yet record causes well enough for either. The C++ layer stays on hold.

The pilot doesn't need finch running. Nothing in `src/` or `server/` depends on this folder.

```sh
pip install -r server/requirements.txt
# Make test projects: 4 of 30 facts
python research/causal/generate.py --projects 4 --size 30 --seed 1 --out research/data/projects
# Say what the pilot would run. Add --yes to start it, which uses Claude usage
python research/causal/run.py --projects research/data/projects --out research/data/pilot
# Score what it saved
python research/causal/report.py research/data/pilot
# The tests, which start no Claude sessions
python -m pytest -q research/tests
```

**Question:** does an agent answer better when it can follow recorded causes as a graph, compared with reading the same causes as text?

## What others have done

| Work | What it covers | What it leaves open |
|---|---|---|
| [Memories That Outlive Their Reasons](https://arxiv.org/abs/2610.25123) | Withdraws a stored check when something it was derived from fails. Its flat baseline keeps the relations as sentences. | Agents asking why, or what a removal would affect |
| [PACMI](https://arxiv.org/abs/2610.05732) | Marks memories stale along given dependency edges | Always two hops; no test of marking too much |
| [Structural lineage vs. stale state](https://arxiv.org/abs/2611.35443) | Which derived memories need repair, at depths 1 to 5 | Software decisions, "why" questions |
| [causal-memory](https://github.com/JingxuanC/causal-memory) | An MCP server with cause edges and its own benchmark | A baseline given the same causes as a text list |

So causal memory isn't new, and neither is finding outdated reasons. What we haven't found tested is all of this together: software decisions, an agent asking why / what breaks / what lost its reason, and a baseline with exactly the same causes as text. That is what this phase adds.

## Data model

A new `facts` layer beside `history` and `commits`. The engine doesn't change.

| Key | Holds | Merging keeps |
|---|---|---|
| `fact/<id>` | Text, status (live or retired), and the ids of its causes | Every version |
| `idx/fact/<word>/<id>` | Keyword index | Newest only |
| `idx/effect/<cause>/<effect>` | Empty: the way from a cause to its effects | Newest only |

Causes are in the record itself, so only the other direction needs an index. Because every version of a record is kept, the graph as it was at any point can be rebuilt.

This layer is on hold. If it is built, the rules are:
- A fact and its index entries are written in one batch.
- A write that would make a cycle is refused.
- A fact recorded without causes is a root, not an orphan.
- One surviving cause is enough to support a fact. A fact is **orphaned** when it is live and had causes, but every one is retired, deleted or itself orphaned.
- Orphans are worked out when asked for, never stored, so they can't go stale.
- Purging a fact also removes the `effect` entries on both sides of it.

Tools: `why(id)`, `impact(id)` and `orphans()`. `impact` keeps two groups apart: everything downstream, and the part that would lose its last cause.

## What is compared

| Setup | Facts | Causes | Tools |
|---|---|---|---|
| No causes | Same | None | search, read |
| Text | Same | Written in each fact, with ids | search, read |
| Graph | Same | Same as Text | search, read, why, impact, orphans |
| Everything in the prompt | Same | Same as Text | None |

**Graph against Text is the result.** Graph against No causes would mostly show that more information helps. Text is a fair opponent: searching for a fact's id finds the facts that name it as a cause. The last setup shows whether memory tools are needed at all at that size.

## Test set

- **Made-up projects** from a seeded generator: software decisions with a known graph. It includes chains, facts with several causes, and similar but unrelated facts. Reasons are deliberately unusual, so that a model can't guess them from general knowledge.
- **One real project:** finch's own decisions, with causes labelled by hand. Reported separately, since it is a single project.
- **Two sizes**, 30 and 300 facts, because a small project fits in the prompt.

| Question | Right answer |
|---|---|
| Why do we do X? | Every cause behind it, back to the roots |
| What loses its reason if X goes? | The facts left with no surviving cause |
| Which decisions have lost their reason? | The orphans |
| Is it safe to drop X? | Yes or no |
| What does fact X say? | A plain lookup, where the graph shouldn't help |
| Why X, when no reason was recorded? | "Not recorded" |

Depth is how many hops the furthest fact in the answer is from the one asked about, by the shortest way. "Why" and "what loses its reason" are asked at depths 1 to 4. The others have no depth.

Each project has 10 questions: 2 why, 2 what loses its reason, 1 orphans, 2 is it safe (one yes, one no), 2 lookups and 1 with no recorded reason. Odd-numbered projects ask at depths 1 and 3, even-numbered ones at 2 and 4.

## Scoring

- The agent answers with fact ids (or yes or no), so scoring is by code against the known graph, with no model as judge.
- Main score: F1 over ids, which penalises both missed and invented ones. Where the right answer is no ids, any id scores 0. Giving no readable answer always scores 0. Also exact match, tokens, tool calls and time.
- Each question runs in a new session, with the same model, prompt and limits in every setup.
- Compare setups question by question. Get 95% intervals by resampling whole projects, since questions about one project aren't independent.

Decided before running, for questions 2 or more hops deep:
- **The graph helps** if it beats Text by at least 10 points of F1 and the interval excludes zero, without losing more than 5 points on plain lookups.
- **Otherwise it doesn't**, and we report that. If scores tie but the graph uses far fewer tokens, that is a finding about cost, not quality.

## Charts

1. **Score by depth**, one line per setup, with intervals. The main chart: if the idea works, Text falls with depth and Graph stays level.
2. **Graph minus Text for each question type**, as dots with intervals around a zero line.
3. **Score against tokens used**, one point per setup and project size.

Drawn with matplotlib from the saved raw results, so anyone can redraw them. A small script also draws a project's cause graph with Mermaid, to check the test data by eye.

## Order of work

| # | Step | Check |
|---|---|---|
| 1 | Generator and scorer: **done** | Right answers score 1, missing ones 0, and the same seed gives the same project |
| 2 | Pilot with the graph tools in plain Python, 4 projects and 3 setups (120 sessions): **done** | Text is neither near 0 nor near 1. It was near 1, so this failed |
| 3 | Decide whether to go on: **done** | The graph's lead on multi-step questions was 0, so not to the C++ layer yet |
| 6 | Claude records the facts itself, from conversations: **done** on made-up ones | [RECORDING.md](RECORDING.md). It missed the limits set in advance |
| 4 | On hold: the `facts` layer in C++, and its tools | Same answers as the Python version on random graphs; survives the kill test |
| 5 | On hold: full run on finch, and the charts | The rule above |

The pilot comes before the C++ because storage can't change which facts come back, only how fast. Step 6 matters most for daily use: steps 1 to 5 assume that the causes were recorded correctly.

Runs cost usage, so they are started by hand, never in CI. The pilot doesn't use a database, and the full run will use temporary ones.

## How the pilot runs

- `memory.py` stands in for finch, with the same search rules. The Text setup says in its search tool that searching for an id finds the facts it caused, so it isn't held back by not knowing.
- Tests answer the questions exactly with Text's tools alone (for lookups, they check that a search finds the fact). So whatever Text gets wrong is the agent's doing, not missing information.
- Sessions run without the user's `CLAUDE.md`, memory, settings or other tools. The run stops if Claude has any tool that isn't the setup's.
- Running out of turns scores 0. A session that breaks or times out isn't saved, and is tried again next time.

## Rules for the next test

- Commit the question, limits and analysis alone, before any session runs. Add results below them, and list any change of plan.
- Give an interval for each main result, with projects as the unit. Choose the number of projects from the smallest difference that would change a decision.
- Test the test: include a case with a known difference, and check that it shows up.
- Keep some projects or conversations unopened until the method is final, and use them once.

## Known limits of the test set

- **The graph tools return the answer**, worked out by code. So the graph scoring high is expected. What matters is how far Text falls behind, and at what cost.
- **Deeper questions also have longer answers.** With 30 facts, a typical "why" answer goes from 1 id at depth 1 to 7 at depth 4. So a score that falls with depth may be falling with length. Comparing two setups on the same question is still fair. The results should also be shown by answer length.
- **Causes are random**, so they don't make sense as engineering. That stops guessing, but it means only the real project can show how this works on real reasons.
- **Some lookup questions are badly put**: they ask how something is done when the fact says that it isn't. To fix before the next run.
- **Orphan lists get long** with 300 facts: 7 to 72 ids in 20 test projects.

**You can explain:** why is Text, and not No causes, the fair baseline?
