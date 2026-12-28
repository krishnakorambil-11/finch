# Phase 3: should agents share a memory?

**Final, 2026-12-28: built, and practiced on one team that isn't used again. The real run hasn't started.** Once it has, nothing above "Results" changes. Any change of plan is listed there.

## Hypothesis

**Agents that share a memory of bugs solve repeat bugs with less work than agents that each keep their own.**

**Why we expect it.** In [phase 1](../phase1/PLAN.md#results), what helped most was knowing which fixes had already failed. An agent working alone has to find that out itself, even if a teammate already has. A shared memory should save it those tries.

**Why it might be wrong.**

- A shared memory is bigger, so more of what a search finds is irrelevant, and reading it costs tokens.
- A bug can look like a teammate's and have another cause. The saved fix then sends the agent the wrong way.
- Saving costs something every time, and most bugs may never come back.

**What would prove it wrong.** Either of these:

- On bugs a teammate has already met, sharing doesn't take fewer tokens than separate memories: the 95% interval for the difference includes 0.
- Sharing solves fewer bugs overall, by more than 5 points on average.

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

**Solving a bug.** The agent gets the error, 8 changes it could make, and a tool that makes one and runs the tests. The output says whether the bug is gone. It has 5 tries, and is told that one of the changes works. Bugs with the same kind of error have the same 8 suspects, so knowing what failed is worth something. Which change works is drawn by lot, as in phase 1, so it can't be worked out from general knowledge. Without memory, about 5 bugs in 8 should be solved.

**Saving.** The agent then saves what it learned, in the same session, with every field phase 1 found worth saving. Later agents get those records, mistakes included.

**The memory is finch itself**, in temporary folders: the engine from `main`, and the server from `fix/save-debug-fields` (`29382df`). Phase 1 used an imitation of it. No Kubernetes is needed: agents take turns, so this doesn't test many writing at once.

**Size:** 12 teams × 25 bugs × 6 setups = 1,800 sessions with Claude Haiku 5.5, about $3.70 at list prices. The smallest difference that would matter to us is about 2,000 tokens a bug, a tenth of what one takes with a memory. In practice, the difference between Team and Own varied by 4,000 to 6,000 tokens from bug to bug. That gives a margin of about 1,400 to 1,900 tokens with 6 teams and 800 to 1,200 with 12, before counting that teams differ too. So 6 might not show it.

## Measures

- **Solved:** the share of bugs fixed within 5 tries.
- **Work:** tokens as priced, as in phase 1: a written token counts as 5, and one sent again in the same session as 0.1. It includes searching, reading, trying and saving.
- **Tries** used, with the one that worked.
- **What a try would have to cost** for sharing to take less work than separate memories, if it doesn't already. A try is about 500 tokens of test output here, and far more in real work.

**The sweet spot** is the setup with the highest value of solved bugs minus work, at 20,000 tokens for each solved bug. As in phase 1, it is clear if it is best in at least 90% of 10,000 resamples of the teams. If not, we name every setup that is best in at least 10%, and prefer the one that takes the least work. Perfect search can't be the sweet spot.

Intervals are 95% t intervals over the 12 teams.

## Is the test itself sound?

It counts only if all of these hold:

- **Memory can help:** perfect search solves more repeat bugs than None, and the interval excludes 0.
- **Answers can't be guessed:** with no memory, the first try works for at most 1 bug in 4. Luck gives 1 in 8.
- **Later bugs aren't just easier:** with no memory, the fifth agent takes no less work than the first. The interval for the difference includes 0.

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
5. **When sharing pays off:** the best setup by how many bugs are repeats, by what a solved bug is worth, and by what a try costs.

## Limits, known now

- **We chose the mix of bugs.** With more repeats, sharing looks better. So the main numbers are for each kind of bug, and graph 5 shows what share of repeats sharing needs to pay off. We don't know that share for real teams.
- **A try is cheap here.** Real ones mean reading and changing code. That makes each try saved worth more in real work than in this test.
- **All suspects are known, and one always works.** Real bugs don't come with a list.
- **Bugs from other codebases never mislead here.** They are only irrelevant, so Everything tests size, not confusion.
- Made-up bugs, one small model, 12 teams.
- Agents only add records. Nobody corrects a wrong one.

## What practice changed

Three runs of one team, 450 sessions, $0.91. The hypothesis stayed as it was.

1. **Wrong options were drawn anew for each bug**, so knowing what had failed was worth almost nothing. Bugs with the same kind of error now share their suspects.
2. **The changes had letters, which differed from bug to bug.** An agent read "A, C, E, F and G failed" in an old record, applied it to its own list, and saved that the right change had failed. Others believed it and gave up. The letters are gone.
3. **Some agents stopped with tries left.** The prompt now says that one of the changes works and that they shouldn't stop early. In the last run none did.
4. **"Memory can help" compared work with that of agents that never save**, which no memory could win. It now compares bugs solved.
5. **12 teams instead of 6**, for the margin above.

In the last run, the test was sound as far as one team can tell: perfect search solved 58 points more repeats than None, and the first try worked for 12% with no memory. Team took about 2,100 tokens less than Own on bugs a teammate had met. None had the highest net value at 20,000 tokens a solved bug, as saving and searching cost more than the tries they saved. One team proves none of this.

## Steps

1. ~~Build the bugs, the trying tool and the runner, with tests that start no sessions.~~
2. ~~Practice on one team. Fix the test, not the hypothesis.~~
3. ~~Commit this plan, final.~~ Ask before the real run.
4. Run, score, draw, and write the results below.

`--finch` is a folder with `finch_server.py` and the `finch_engine` module, built as in [CLAUDE.md](../../CLAUDE.md):

```sh
python research/causal/team.py --finch research/data/finch --out research/data/team
python research/causal/report_team.py research/data/team
```

## Results

Not run yet.

**Added on 2026-12-28, after the run had started but before anyone looked at a result:** the graphs, `chart_team.py`, drawn from practice data alone. "When sharing pays off" became two images, one for what a try costs and one for what a solved bug is worth. Both leave out bugs that the same agent had met before.
