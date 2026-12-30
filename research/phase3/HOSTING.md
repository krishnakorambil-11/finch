# Phase 3: how much smarter does each added agent make the others, and when does that pay for hosting?

**Final, 2026-12-30: built, and practiced on one crew that isn't used again. The real run hasn't started.** Once it has, nothing above "Results" changes. Any change of plan is listed there.

The [first test](PLAN.md) asked whether sharing helps. This asks whether it saves enough money to pay for itself.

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

Two, one image each, with the number of agents, 1 to 10, along the bottom:

1. **Performance.** How many percent fewer tries an agent needs than one alone with its own finch. Where the line goes flat, another agent's notes stop helping.
2. **Money saved in a month against the hosting bill.** Where the lines cross, sharing pays for itself. It is an estimate: Haiku's tokens at Opus prices, with 50 bugs a month for each agent. Kubernetes on Amazon is left out, as its price is far above the others.

Tokens for each bug, and how they compare with no memory, go in the text.

## The test

It all runs on one computer. Nothing is hosted, because where finch runs doesn't change what it returns. Hosting is priced from the providers' lists.

- **Team sizes:** 1, 2, 3, 5, 7 and 10. The first test had only 1, 2 and 5. A team of 1 is an agent with its own finch.
- **A crew is 10 agents with 5 bugs each.** The same 50 bugs are met in the same order at every team size. Only whose notes an agent can search changes: its own, and those of the next one, two, four, six or nine agents around a circle. So the sizes are compared on exactly the same bugs. It isn't quite the same as separate teams, since a teammate's notes were written with the help of others further round.
- **Each agent brings its own bugs**, the same number each, so a bigger team has more notes.
- **Real tries.** Agents get a small made-up codebase, and tools to read it, change it and run its tests. So a try costs what it costs, instead of the 500 tokens or so of the first test. A try is one run of the tests after a change. The code calls an in-house library that needs one of 8 options, and which one isn't written down, so it has to be tried or known. Claude's code is checked by reading it. It is never run.
- **Repeats** have the same cause in another part of the code, as before. Whether a bug comes back is drawn by lot from a list of 20 causes that all agents share. So with 10 agents, about 6 bugs in 10 were met before by someone, and with one agent 1 in 10. We chose the length of the list, so we also show the result for bugs that nobody met and bugs that a teammate met, separately.
- **Size:** 10 crews × 50 bugs × 7 setups (no memory and six sizes) = 3,500 sessions with Claude Haiku 5.5, about $13 at list prices. In practice, that gives a margin of about 0.2 tries and 1,000 tokens a bug, before counting that crews differ too. The savings seen were 0.5 to 1.7 tries, and 1,400 to 5,900 tokens.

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
- **How often bugs come back is our choice.** We don't know it for real teams. It also decides where the gain levels off: with a longer list of causes, that takes more agents.
- **Every bug has the same kind of fix**, one of 8 options, so a note about it is easy to use again. In real code, notes help less directly.
- **Our count of the cost is about 8% below what Claude Code reports.** It is the same for every size, so savings are slightly understated.
- Made-up code, one small model.
- **finch can't be hosted for a team yet.** It has no logins or secure connection, and only accepts connections from its own computer. Building that isn't counted.
- Agents take turns, so many writing at once isn't tested.
- People on a flat subscription don't pay for each token, so for them the saving is in usage limits, not money.

## What practice changed

Two runs of one crew, 700 sessions, $2.63. The hypothesis stayed as it was.

1. **Some agents gave up**, 9 of 350. One option asked "the main database", and an agent wouldn't try that without permission, though it was the right one. It saved a note saying so, and others who read it gave up too. The options are now harmless, and agents are told that nothing they try can do damage and that there is nobody to ask. In the second run, all 350 bugs were solved.
2. **Two graphs instead of three.** Performance is shown as percent fewer tries, and tokens are given in the text.

In the second run, an agent alone needed 4.3 tries and one sharing with six others 2.5. At 50 bugs a month each, the saving reached $6 at 7 agents and never $12. No memory took the fewest tokens, 22,000 against 35,000 for an agent alone. One crew proves none of this.

## Steps

1. ~~Agree on this plan.~~
2. ~~Build the codebase, the bugs and the tools, with tests that start no sessions.~~
3. ~~Practice on one crew. Fix the test, not the hypothesis. Set the number of crews.~~
4. ~~Commit the final plan.~~ Ask before the real run.
5. Run, score, draw, and write the results below.

`--finch` is a folder with `finch_server.py` and the `finch_engine` module, built as in [CLAUDE.md](../../CLAUDE.md):

```sh
python research/causal/hosting.py --finch research/data/finch --out research/data/hosting --crews 10
python research/causal/report_hosting.py research/data/hosting
```

## Results

Run on 2026-12-30: 10 crews, 3,500 sessions, $13.32. Every bug was solved, and no agent ran out of turns.

**The hypothesis mostly held. Sharing made each agent better, by less each time from 5 agents on. It saved tokens, and enough money to cover a small server at about 7 agents. But no memory at all was the cheapest.** [The two graphs](hosting/charts/README.md), explained in plain words.

| Agents sharing | Tries for a bug | Fewer than alone | Solved at the first try | Tokens for a bug | Of those, reading notes |
|---|---|---|---|---|---|
| No memory | 4.88 | | 10% | 23,300 | 0 |
| 1, alone | 4.53 | | 18% | 36,200 | 500 |
| 2 | 4.28 | 6% (3 to 8) | 23% | 35,700 | 700 |
| 3 | 4.08 | 10% (5 to 14) | 27% | 35,100 | 900 |
| 5 | 3.43 | 24% (17 to 30) | 38% | 32,500 | 1,200 |
| 7 | 3.14 | 30% (26 to 35) | 43% | 31,200 | 1,400 |
| 10 | 2.93 | 35% (32 to 38) | 49% | 30,700 | 1,700 |

In brackets: 95% intervals. Tokens are weighted by price, so a written one counts as 5.

### Performance: yes, and still rising a little at 10

- The tries saved are clear of zero at every size, from 0.25 (0.15 to 0.35) with 2 agents to 1.60 (1.43 to 1.76) with 10.
- **Levelling off:** by our rule, not before 10, the largest size tested. 7 agents get 87% of the saving that 10 do, just short of the 90% we asked for. So we can't say where it stops.
- Each added agent brings about 4 to 6 points up to 3 agents, 7 from 3 to 5, 3 from 5 to 7, and fewer than 2 from 7 to 10. "By less each time" holds only from 5 on.

### Tokens: yes, from 3 agents

- Compared with an agent alone, 3 agents save 1,100 tokens a bug (250 to 1,950), and 10 save 5,500 (4,200 to 6,800). With 2, it could be chance.
- Reading more notes cost little: about 1,200 more tokens with 10 agents than alone.
- **All of the gain comes from bugs a teammate had met.** With 10 agents, those took 3.1 fewer tries and 12,500 fewer tokens. Bugs that nobody had met took 3,100 *more* tokens (1,700 to 4,500), and no fewer tries.

### Money: yes for a small server, at Opus prices

Agents needed before the saving covers the hosting:

| Hosting for a month | 10 bugs a month each | 25 | 50 | 100 |
|---|---|---|---|---|
| One small server, $6 | Not by 10 | Not by 10 | **7** | 5 |
| Cheap Kubernetes, $12 | Not by 10 | Not by 10 | Not by 10 | 7 |
| Kubernetes on Amazon, $73 | Not by 10 | Not by 10 | Not by 10 | Not by 10 |

- **The crossings are not exact.** At 50 bugs each, 7 agents save $6.08 a month, with an interval of $4.61 to $7.55. 10 agents save $9.58 ($7.17 to $11.99), which is clear of $6 but just short of $12.
- **At Haiku's own prices, sharing never pays for hosting.** 10 agents with 50 bugs each save $0.29 a month.

### No memory is the cheapest

An agent with no memory needed the most tries, but the fewest tokens: 12,900 fewer for a bug than an agent alone with finch, and 7,400 fewer (5,700 to 9,100) than one sharing with nine others. For 10 agents with 50 bugs each, dropping finch would save about $24 a month at Opus prices, against $9.58 for sharing it.

So "sharing pays for hosting" is true only for a team that wants a memory anyway. Reading notes is a small part of what a memory costs. The rest comes with using it: finch's instructions and tools, searching and saving.

Worked out afterwards, not planned: 10 agents sharing need about 2 tries fewer than agents with no memory. So sharing would break even if each try cost about 3,800 tokens more than in this test. Real tries, with more code to read and longer test output, may well cost that. We haven't measured it.

### What each part says about the hypothesis

| Part | Would have been wrong if | Result |
|---|---|---|
| Performance | The interval includes 0 at every size | Held, at every size |
| Tokens | The same for the cost of a bug | Held, from 3 agents |
| Money | It doesn't cover $6 at 100 bugs a month each | Held, from 5 agents |

### Changes to the plan, and what went wrong

- **The run was interrupted twice.** The computer went to sleep once, which stopped 5 sessions. Later, finch didn't start for 2 sessions, and we don't know why. Those 7 weren't saved or counted. They were run again with the same settings, and no scores had been looked at.
- **Memory, checked as promised:** finch used at most 89 MB with all 3,000 notes from this test saved in it. That was on Windows, so it is a rough check, but 1 GB looks like plenty.
- The scoring and graphs are as they were committed before the run. Only the break-even price of a try, and what no memory would save in a month, were added after seeing the results.

The [results folder](hosting/) has every session's outcome, the settings, and what each memory held at the end.
