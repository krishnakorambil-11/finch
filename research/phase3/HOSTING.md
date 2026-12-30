# Phase 3: how much smarter does each added agent make the others, and when does that pay for hosting?

**Draft, 2026-12-30. Nothing is built or run.** The [first test](PLAN.md) asked whether sharing helps. This asks whether it saves enough money to pay for itself.

## Questions

Each agent added to a team brings notes that the others can search. That pulls two ways: more notes to read costs tokens, but a smarter agent wastes fewer tokens on wrong tries.

1. **Performance:** how many fewer tries does an agent need as more agents share notes with it, and after how many agents does that level off?
2. **Tokens:** do the tries avoided save more than the extra notes cost to read?
3. **Money:** from how many agents does the saving cover the cost of hosting one shared finch? An agent with its own finch runs it for free on its own computer.

## Hypothesis

**Each added agent lowers the number of tries it takes to solve a bug, by less each time. The tries avoided save more tokens than the extra notes cost. The hosting bill stays about the same, so from some number of agents on, sharing pays for it.**

**Why we expect it.** In the first test, agents sharing with four others needed 0.7 fewer tries for each bug than agents on their own, and later agents had it easier than earlier ones. In real work a try means reading code, changing it and running tests, so each one avoided should save real money.

**Why it might be wrong.**

- In the first test, sharing did **not** save tokens over all bugs. It cost about 655 more for each, and that could be chance. It saved only on bugs a teammate had met. Tries there were almost free.
- More notes can also mislead: a bug that only looked like an old one cost more with a shared memory.
- Few bugs may come back in a real project.

**What would prove it wrong.** Compared with agents that each have their own finch, for teams of up to 10:

- **Performance:** the 95% interval for the tries saved includes 0 at every team size.
- **Tokens:** the same for the cost of a bug.
- **Money:** the saving doesn't cover the cheapest hosting, at 100 bugs a month for each agent.

Each can fail alone. Agents could get smarter without getting cheaper.

## What we measure

| | How |
|---|---|
| **Performance** | Tries until the bug is solved. Fewer is smarter |
| **Tokens** | Everything a bug takes: searching, reading notes, trying and saving. Reading notes is also shown on its own |
| **Money saved** | Cost of a bug with an own finch, minus the cost with a shared one |

- **Every bug is worked on until it is solved**, with a high limit for safety. Then every setup ends with the same bugs solved, and only the tries and the cost differ. No made-up price for a solved bug is needed. If more than 1 bug in 50 hits the limit, the limit or the bugs are wrong, and practice has to fix that.
- **Levelling off:** the smallest team that gets at least 90% of the largest saving in tries.
- **Paying for hosting:** the smallest number of agents where

> agents × bugs each one meets in a month × saving on a bug ≥ hosting for a month

- **No memory** is shown as a reference line, not used for the saving. If it is the cheapest, we say so: then a free finch isn't worth its tokens either, whoever hosts it.

## Graphs

One image each, with the number of agents, 1 to 10, along the bottom:

1. **Tries for each bug.** Where the line goes flat, another agent's notes stop helping.
2. **Tokens for each bug**, with the part spent on reading notes shown apart.
3. **Money saved in a month against the hosting bill.** Where the lines cross, sharing pays for itself.

## The test

It all runs on one computer. Nothing is hosted, because where finch runs doesn't change what it returns. Hosting is priced from the providers' lists.

- **Team sizes:** 1, 2, 3, 5, 7 and 10. The first test had only 1, 2 and 5. A team of 1 is an agent with its own finch.
- **Each agent brings its own bugs**, the same number each, so a bigger team has more notes.
- **Real tries.** Agents get a small made-up codebase, and tools to read it, change it and run its tests. So a try costs what it costs, instead of the 500 tokens or so of the first test. A try is one run of the tests after a change.
- **Repeats** have the same cause in another part of the code, as before. Whether a bug comes back is drawn by lot from a list of causes that all agents share. We choose how long the list is, so we also show the result for bugs that nobody met and bugs that a teammate met, separately.
- **Number of teams and sessions:** set after practice on one team, from how much the results vary. The cost of the run is shown before it starts.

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

**We run Haiku, and use Opus prices for the money.** Opus costs 40 times what Haiku does to read and write, and is closer to what a team might code with. It is an estimate: we price Haiku's tokens as Opus, which would use a different number of them, and might need fewer tries. The real cost with Haiku is reported too.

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
