# Phase 3 graphs

Phase 3 asks whether agents should share a memory of bugs. Teams of five agents fixed 25 made-up bugs each, some of which came back in another form. The **sweet spot** is the setup that leaves the most value after paying for the work.

**The answer: sharing beats separate memories, but when a wrong try is cheap, no memory is the better deal.** Graphs 1 to 4 show the test. Graphs 5 and 6 show when that would change.

Some words used below:

- **Work:** the tokens a bug takes, including searching, trying fixes and saving. Tokens are weighted by price, so a written token counts as 5 read ones.
- **Try:** one possible fix, made and tested. Each agent had 5 for a bug, and 8 fixes to choose from.
- **Setup:** what an agent can search.

| Setup | What an agent can search |
|---|---|
| No memory | Nothing |
| Own | What it saved itself |
| Pair | That, and what one teammate saved |
| Team | What all five agents saved |
| Everything | That, and 100 bugs from other codebases, which is how finch is used now |
| Perfect search | Team, but the right record is handed over. Not a real option: it shows what searching costs |

[Full results](../PLAN.md#results).

## What happened

### 1. Bugs solved against work

![Bugs solved against work, one point for each setup](1-solved-and-work.png)

**How to read it:** each dot is a setup. Higher means more bugs solved, and further right means more work, so the top left is best. The thin bars show the margin of error. The dashed line passes through the sweet spot: a dot above it would be a better deal, and one below it is a worse deal.

**What it shows:** the blue dots go almost straight up. Sharing more widely solves more bugs, from 63% to 77%, for little more work. But having any memory is a big step to the right, from about 7,400 tokens to about 20,000.

### 2. The sweet spot

![Value left after paying for the work, for each setup](2-sweet-spot.png)

**How to read it:** each bar is the value of the solved bugs minus the work, in thousands of tokens. The tallest bar is the sweet spot, and a bar below zero costs more than it gives. The black dots are the 12 teams. The last row says how often that setup wins when the teams are drawn again at random, 10,000 times.

**What it shows:** no memory wins every time. Among the memories, Team is the best, but the gaps between them are small enough to be chance.

**Be careful:** this assumes that a solved bug is worth 20,000 tokens and that a wrong try costs about 500. The 100% doesn't cover those. Graphs 5 and 6 do.

### 3. The first agent to the fifth

![Work on the same kind of bug, from the first agent to the fifth](3-first-to-fifth.png)

**How to read it:** all five agents meet the same cause, one after another. Each line follows the work from the first agent to the fifth. A falling line means that later agents gain from earlier ones.

**What it shows:** only the shared memory falls, by about 3,300 tokens. Separate memories stay flat, because each agent starts from nothing. No memory stays flat too, which shows that the later bugs weren't just easier.

### 4. Where sharing helps, and where it hurts

![Work with a shared memory minus own memory, for each kind of bug](4-help-and-harm.png)

**How to read it:** each bar compares a shared memory with separate ones. Left of zero means that sharing took less work, and right means more. If the thin line crosses zero, the difference could be chance.

**What it shows:** sharing saves work when a teammate has met the bug. It costs the most when a bug only looks like an earlier one, as the agent has more to read that doesn't apply. The second row could be chance.

**Be careful:** this is only about work. Sharing also solved more of the bugs that a teammate had met: 92% against 64%.

## When would a memory pay off?

These two are calculated from the test, not tested themselves. Each box names the setup that would leave the most value. They don't show how close the others were. Team and Everything are often close, so read orange and blue together as "a shared memory".

### 5. If a try costs more

![The best setup by what a try costs and how many bugs are repeats](5-if-tries-cost-more.png)

**How to read it:** find how many of your bugs a teammate has met before along the bottom, and how many extra tokens a try costs up the side. The box is the best setup. The bottom row is this test.

**What it shows:** real tries mean reading and changing code, so they cost more than here. If 4 in 10 bugs are repeats, sharing wins somewhere between 10,000 and 20,000 extra tokens a try. If only 1 in 10 are, it doesn't win even at 50,000.

### 6. If a solved bug is worth more

![The best setup by what a solved bug is worth and how many bugs are repeats](6-if-solving-is-worth-more.png)

**How to read it:** as graph 5, but the side is what a solved bug is worth to you. Graph 2 used 20,000.

**What it shows:** with tries as cheap as here, a solved bug has to be worth between 50,000 and 100,000 tokens before sharing wins, if 4 in 10 bugs are repeats. Separate memories never win a box in either graph.

## Limits

- We chose the mix of bugs. We don't know how many bugs come back in real teams, which is why graphs 5 and 6 show a range.
- The bugs were made up, and always came with a list of fixes, one of which worked.
- One small model, Claude Haiku 5.5, and 12 teams.

## Draw them again

```sh
python research/causal/chart_team.py research/phase3/results research/phase3/charts
```
