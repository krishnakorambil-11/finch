# Phase 3 graphs: what each added agent brings

Ten agents fixed 5 made-up bugs each, in the same order every time. Only one thing changed: how many agents' notes each one could search. That was repeated with 10 different crews.

**The answer: more agents sharing makes each one better, and it was still helping a little at 10. The money it saves covers a $6 server at about 7 agents, if each meets 50 bugs a month. But no memory at all is still the cheapest.**

Some words used below:

- **Try:** a change to the code, followed by a run of the tests. Fewer tries means the agent knew more. Every bug was solved, so tries are what tells the setups apart.
- **An agent alone:** it has its own finch, and finds only what it saved itself. Both graphs compare with this.
- **Thin vertical bars:** the margin of error. The dot is the average of the 10 crews, and the bar is the range that the true number is probably in (a 95% interval). The more the crews disagreed, the longer the bar.
  - If a bar reaches the zero line, the gain could be chance. That happens only in graph 2, with 2 agents.
  - If a bar crosses a hosting price, we can't be sure that the price is covered.
  - The bars only cover luck between crews, not what we assumed, such as 50 bugs a month or Opus prices.

[Full results](../../HOSTING.md#results).

## 1. How much better each agent gets

![Percent fewer tries than an agent alone, for 1 to 10 agents sharing](1-performance.png)

**How to read it:** go right to add agents that share their notes, and up for fewer tries on each bug. A steep line means that each new agent helps a lot. A flat one means that another agent adds nothing.

**What it shows:** with 10 agents sharing, each needs 35% fewer tries: 2.9 for a bug instead of 4.5. The gain slows down after 5 agents. From 3 to 5, each new agent adds about 7 points. From 7 to 10, each adds fewer than 2.

**Be careful:** the line hasn't gone flat at 10, so we don't know where it would. That depends on how often bugs come back, which we chose: with 10 agents, about 6 bugs in 10 had been met before by someone.

## 2. The money saved against the hosting bill

![Dollars saved in a month for 1 to 10 agents, with two hosting prices](2-money.png)

**How to read it:** the blue line is what the whole team saves on tokens in a month by sharing one finch instead of having one each. The dashed lines are what hosting that finch costs. Where blue crosses a dashed line, sharing pays for itself.

**What it shows:** blue reaches the $6 server at 7 agents, and doesn't reach the $12 Kubernetes by 10. Two or three agents save almost nothing.

**Be careful:**

- At 7 agents the thin bar goes both above and below $6, so that crossing could be a bit earlier or later. At 10 agents, all of the bar is above $6.
- It is an estimate. The test ran on Haiku, and its tokens are priced as if they were Opus. At Haiku's own prices, 10 agents would save about $0.29 a month, which covers nothing.
- It assumes 50 bugs a month for each agent. With 100, the $6 server pays off at 5 agents and the $12 Kubernetes at 7. With 25 or fewer, neither does by 10.
- It compares with an agent that has its own finch. An agent with no memory needed the most tries, but cost less than any of these.

---

Drawn by `research/causal/chart_hosting.py` from the [results](../results.jsonl).
