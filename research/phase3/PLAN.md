# Phase 3: should agents share a memory?

**Draft, 2026-12-28. Nothing has been built or run.** Once the first real session starts, nothing above "Results" changes. Any change of plan is listed there.

## Hypothesis

**Agents that share a memory of bugs solve repeat bugs with less work than agents that each keep their own.**

**Why we expect it.** In [phase 1](../phase1/PLAN.md#results), what helped most was knowing which fixes had already failed. An agent working alone has to find that out itself, even if a teammate already has. A shared memory should save it those tries.

**Why it might be wrong.**

- A shared memory is bigger, so more of what a search finds is irrelevant, and reading it costs tokens.
- A bug can look like a teammate's and have another cause. The saved fix then sends the agent the wrong way.
- Saving costs something every time, and most bugs may never come back.

**What would prove it wrong.** Either of these:

- On bugs a teammate has already met, sharing doesn't take fewer tokens than separate memories: the 95% interval for the difference includes 0.
- Sharing solves fewer bugs overall, by more than 5 points.

The second question is the one this phase started from: **does the fifth agent to meet a kind of bug solve it with less work than the first?**

## The setting we change

How much of the team's experience an agent can search:

| Setup | What an agent can search |
|---|---|
| None | Nothing |
| Own | What it saved itself |
| Pair | That, and what one teammate saved |
| Team | What all five agents saved |
| Everything | That, and 100 bugs from other codebases. This is how finch is used today: one history for all projects |
| Perfect search | Team, but the right record is handed over if there is one. Not a real option: it shows what search costs us |

## The test

**A team** is five agents working on one made-up codebase. They take turns, and each meets 5 bugs, so 25 for each team:

| Kind of bug | For each team | What it tests |
|---|---|---|
| Common: 2 causes, each met once by all five agents | 10 | Is the fifth agent better off than the first? |
| Shared by two: 2 causes, each met by two agents | 4 | Does it matter how widely we share? |
| Own repeat: 2 causes, each met twice by one agent | 4 | Does a private memory help at all? |
| Lookalike: the error of an earlier bug, with another cause | 4 | Does sharing mislead? |
| New | 3 | What does searching for nothing cost? |

A repeat is never the same bug again. It has the same cause, but in another part of the code and described differently. Otherwise sharing would win by design.

**Solving a bug.** The agent gets the error, 8 changes it could make, and a tool that makes one and runs the tests. The output says whether the bug is gone. It has 5 tries. Which change works is drawn by lot, as in phase 1, so it can't be worked out from general knowledge. Without memory, about 5 bugs in 8 should be solved.

**Saving.** The agent then saves what it learned, in the same session, with every field phase 1 found worth saving. Later agents get those records, mistakes included.

**The memory is finch itself**, with the `save_debug` fixes, in temporary folders. Phase 1 used an imitation of it. No Kubernetes is needed: agents take turns, so this doesn't test many writing at once.

**Size:** 6 teams × 25 bugs × 6 setups = 900 sessions with Claude Haiku 5.5. At phase 1's average that would be about $0.60 at list prices, but these sessions are longer, so expect a few times that. The practice run will give a real figure, and the real run needs a separate go-ahead.

## Measures

- **Solved:** the share of bugs fixed within 5 tries.
- **Work:** tokens as priced, as in phase 1: a written token counts as 5, and one sent again in the same session as 0.1. It includes searching, reading, trying and saving.
- **Tries** before the bug was fixed.

**The sweet spot** is the setup with the highest value of solved bugs minus work, at 20,000 tokens for each solved bug. As in phase 1, it is clear if it is best in at least 90% of 10,000 resamples of the teams. If not, we name every setup that is best in at least 10%, and prefer the one that takes the least work. Perfect search can't be the sweet spot.

Intervals are 95% t intervals over the 6 teams.

## Is the test itself sound?

It counts only if all of these hold:

- **Memory can help:** on repeat bugs, perfect search takes fewer tokens than None, and the interval excludes 0.
- **Answers can't be guessed:** with no memory, the first try works for at most 1 bug in 4. Luck gives 1 in 8.
- **Later bugs aren't just easier:** with no memory, the fifth agent does no better than the first. The interval for the difference includes 0.

Practice uses a team of its own, never the real six.

## Does search hold sharing back?

This is what is left of phase 2. Compare Team with perfect search:

- **Net value within 1,000 tokens a bug:** search is good enough at this size.
- **Perfect search ahead by more, and the interval excludes 0:** search is the limit, and better search becomes a question with a reason behind it.
- **Anything else:** we can't tell.

## Graphs

One image each, explained in a README as in phase 1:

1. **Solved against work**, one point for each setup, with the sweet spot marked.
2. **What is left after paying for the work**, for each setup.
3. **First agent to fifth:** work on a common bug by how many agents met it before, for None, Own and Team.
4. **Help and harm:** work saved or added by sharing, for each kind of bug.
5. **When sharing pays off:** the best setup by how many bugs are repeats, and by what a solved bug is worth.

## Limits, known now

- **We chose the mix of bugs.** With more repeats, sharing looks better. So the main numbers are for each kind of bug, and graph 5 shows what share of repeats sharing needs to pay off. We don't know that share for real teams.
- **A try is cheap here.** Real ones mean reading and changing code. That makes each try saved worth more in real work than in this test.
- Made-up bugs, one small model, 6 teams.
- Agents only add records. Nobody corrects a wrong one.

## Steps

1. Build the bugs, the trying tool and the runner, with tests that start no sessions.
2. Practice on one team. Fix the test, not the hypothesis.
3. Commit this plan, final, and ask before the real run.
4. Run, score, draw, and write the results below.

## Results

Not run yet.
