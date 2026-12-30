# Phase 3: how many agents before a shared memory pays for its hosting?

**Draft, 2026-12-30. Nothing is built or run.** The [first test](PLAN.md) asked whether sharing helps. This asks whether it saves enough money to pay for itself.

## Question

A team that shares one finch has to host it where everyone can reach it. An agent with its own finch runs it for free on its own computer.

**From how many agents does sharing save at least as much in tokens as the hosting costs?**

## Hypothesis

**Sharing saves tokens on each bug, and the saving grows with each agent added, then levels off. The hosting bill stays about the same. So there is a number of agents from which sharing pays.**

**Why we expect it.** In the first test, agents with a shared memory needed 0.7 fewer tries for each bug, and later agents had it easier than earlier ones. In real work a try means reading code, changing it and running tests, so each one avoided should save real money.

**Why it might be wrong.**

- In the first test, sharing did **not** save tokens over all bugs. It cost about 655 more for each, and that could be chance. It saved only on bugs a teammate had met. Tries there were almost free.
- More agents also means more notes to search and read.
- Few bugs may come back in a real project.

**What would prove it wrong.** Any of these, for up to 10 agents:

- Sharing doesn't lower the cost of a solved bug: the 95% interval for the saving includes 0 at every team size.
- The saving is real but doesn't cover the cheapest hosting, at 100 bugs a month for each agent.
- No memory at all is cheaper than a shared one. Then nobody should pay to host it.

## What we measure

**The saving on one bug** = what it costs without hosting − what it costs with a shared finch.

"Without hosting" is the cheaper of two free options: each agent has its own finch, or no memory. We report both.

**Every bug is worked on until it is solved**, with a high limit for safety. In the first test an agent could give up after 5 tries, so a cheap failure looked like a saving. Here every setup ends with the same bugs solved, and only the cost differs. No price for a solved bug is needed.

**The answer** is the smallest number of agents where

> agents × bugs each one meets in a month × saving on a bug ≥ hosting for a month

## The main graph

- **Along the bottom:** number of agents, 1 to 10
- **Up the side:** dollars a month
- **One rising line:** money saved in tokens. **One flat line:** the hosting bill
- **The answer:** where they cross

A second graph shows the saving on one bug by number of agents. Where it goes flat, another agent's notes stop helping.

## The test

It all runs on one computer. Nothing is hosted, because where finch runs doesn't change what it returns. Hosting is priced from the providers' lists.

- **Team sizes:** 1, 2, 3, 5, 7 and 10. The first test had only 1, 2 and 5.
- **Each agent brings its own bugs**, the same number each, so a bigger team has more notes.
- **Real tries.** Agents get a small made-up codebase, and tools to read it, change it and run its tests. So a try costs what it costs, instead of the 500 tokens or so of the first test.
- **Repeats** have the same cause in another part of the code, as before. Whether a bug comes back is drawn by lot from a list of causes that all agents share. We choose how long the list is, so we also show the result for bugs that nobody met and bugs that a teammate met, separately.
- **Setups:** no memory, own finch, and shared finch at each team size.
- **Number of teams and sessions:** set after practice on one team, from how much the saving varies. The cost of the run is shown before it starts.

## Prices, checked 2026-12-30

Hosting for a month. finch is one process with one folder, so it needs one machine however many agents connect.

| Where | Cost a month | Made up of |
|---|---|---|
| One small server | $6 | [DigitalOcean, 1 GB](https://www.digitalocean.com/pricing/droplets) |
| Cheap Kubernetes | from $12 | [DigitalOcean](https://www.digitalocean.com/pricing/kubernetes): free control plane, one machine |
| Kubernetes on Amazon | $73 and a machine | [EKS](https://aws.amazon.com/eks/pricing/): $0.10 an hour for the cluster |

Google charges the same $0.10 an hour, but [a monthly credit of $74.40](https://cloud.google.com/kubernetes-engine/pricing) covers one cluster, leaving the machine. Backups, storage and people's time are left out. We assume that 1 GB is enough for finch, and will check it.

Tokens, for each million, from [Anthropic's list](https://platform.claude.com/docs/en/about-claude/pricing):

| Model | Read | Written | Read again from the cache |
|---|---|---|---|
| Haiku 5.5, prompts up to 100,000 tokens | $0.10 | $0.50 | $0.01 |
| Sonnet 5.6 | $2 | $10 | $0.10 |
| Opus 5.6 | $4 | $20 | $0.20 |

**The model matters a lot.** Opus costs 40 times what Haiku does to read and write. We run Haiku and report its real cost. We then price the same tokens as Sonnet and Opus. That is an estimate, as those models would use a different number of tokens.

## What the first test suggests

A rough guess, made from results we have already seen, and not evidence for this test. With five agents, sharing cost $0.59 less for every 1,000 solved bugs than separate memories (-$0.01 to $1.19), so even that may be chance. At that rate, a $6 server needs about 10,000 solved bugs a month with Haiku. At 40 times the price, it would be about 250, or 50 for each of five agents.

No memory was cheaper than both. So the real question is what happens when a try isn't almost free.

## Limits, known now

- **Bugs a month for each agent is a guess.** We show 10, 25, 50 and 100.
- **How often bugs come back is our choice.** We don't know it for real teams.
- Made-up code, one small model.
- **finch can't be hosted for a team yet.** It has no logins or secure connection, and only accepts connections from its own computer. Building that isn't counted.
- Agents take turns, so many writing at once isn't tested.
- People on a flat subscription don't pay for each token, so for them the saving is in usage limits, not money.

## Steps

1. Agree on this plan.
2. Build the codebase, the bugs and the tools, with tests that start no sessions.
3. Practice on one team. Fix the test, not the hypothesis. Set the number of teams.
4. Commit the final plan, and ask before the real run.
5. Run, score, draw, and write the results here.
