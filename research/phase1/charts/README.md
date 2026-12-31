# Phase 1 graph: how much detail is worth saving?

More detail about a bug helps later, but it costs tokens to write and to read. This graph shows both.

**The answer: save every field finch has, but not the whole conversation.**

![Right answers by level of detail, with the extra tokens for each](performance-by-level.png)

**How to read it:** go right to save more about each bug. Each level adds one thing to the one before, except the last, which saves the whole conversation instead of a record. Up is more right answers. The last row is the overhead: the extra tokens a task costs because of the memory, which is searching and reading it, plus a share of the cost of saving. A written token counts as 5 read ones.

**What it shows:** right answers climb from 20% with nothing saved to 98% at level 4. The big cost is saving anything at all, about 3,900 tokens. All the detail after that adds about 900. The whole conversation costs more and does no better.

**The thin vertical bars** are the margin of error. The dot is the average of the 6 projects, and the bar is the range that the true number is probably in (a 95% interval). They only cover luck between projects.

**Be careful:**

- Half the tasks needed a detail that was put there for them, so more detail was bound to help. What the test really measures is what detail costs.
- Whether level 4 is the best deal depends on what a right answer is worth to you, and how often a saved bug is used. If right answers are worth little, saving nothing is better. [The numbers](../PLAN.md#results).
- Made-up projects, and one small model, Claude Haiku 5.5.

To draw it again:

```sh
python research/causal/chart_detail.py research/phase1/results/detail research/phase1/charts
```
