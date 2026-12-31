# Research: how should an agent's memory work?

The goal is the most right answers for the least overhead. finch is what we test with: it keeps a history of bugs that Claude can search. This file has all of it: what we expected, how we tested it, the graphs, the results, and what they don't show.

## The short version

| Question | What we expected | What we found |
|---|---|---|
| [How much detail is worth saving about a bug?](#1-how-much-detail-is-worth-saving) | A climb that flattens, best at level 3 or 4 of 5 | **Mostly right.** Level 4 is best, but the climb didn't flatten before it. Save the error, fix, cause, failed tries and rejected ideas: 98% right answers against 20% with nothing. Saving the whole conversation costs more and is no better |
| [Should agents share a memory?](#2-should-agents-share-a-memory) | Yes: less work on bugs a teammate has met | **Right, by a small margin.** They also solve more: 75% of bugs against 63% |
| [What does each added agent bring, and when does that pay for hosting?](#3-what-does-each-added-agent-bring) | Fewer tries, by less each time, and savings that cover the hosting | **Mostly right.** 35% fewer tries with 10 agents sharing. About 7 agents cover a $6 server, at Opus prices and 50 bugs a month each |
| [Do causes work better as a graph than as text?](#4-do-causes-work-better-as-a-graph) | Yes, on questions with several steps | **Wrong.** The answers are no better, though they take less work |
| [Can Claude record causes itself?](#5-can-claude-record-causes-itself) | It would miss some, mostly across conversations, but make none up | **Partly right.** It found 68%, short of the 80% we asked for. But 24% of the links it recorded were wrong |

**The catch:** in the two tests where agents fixed bugs, having no memory at all used the fewest tokens. A wrong try was cheap there. Memory gave better results, not lower bills.

Everything here used made-up projects and one small model, Claude Haiku 5.5. Real conversations haven't been tested.

## Words used

- **Tokens:** what Claude reads and writes, weighted by price. A written token counts as 5, and one sent again in the same session as 0.1.
- **Overhead:** the extra tokens that a memory costs: searching, reading and saving.
- **Try:** one possible fix, made and tested.
- **Margin of error:** the range that the true number is probably in, a 95% interval. It is given in brackets in the text, and as thin vertical bars in the graphs, where the dot is the average. If it includes zero, the difference could be chance. It covers luck between groups, not what we assumed.
- **Sweet spot:** the setting that leaves the most after paying for it: the value of right answers minus the tokens.

---

## 1. How much detail is worth saving?

### Hypothesis

**More detail gives more right answers, but the climb flattens, so saving everything isn't the best deal.** We expected level 3 or 4 to be best.

### The test

Claude read the conversation in which a bug was found and fixed, then saved it at one of these levels. They are the fields of finch's `save_debug`, added one at a time.

| Level | What is saved |
|---|---|
| 0 | Nothing |
| 1 | The error and the fix |
| 2 | + the cause |
| 3 | + what was tried and didn't work |
| 4 | + ideas that were turned down, and why |
| 5 | The whole conversation instead, without Claude's work |

- 6 projects of 4 bugs, with 12 other bugs already in the memory.
- 10 tasks for each project, each in a new session: what fixed it, what would show that it's the same cause, what to try when that fix is gone, what would make a rejected idea possible, and a bug that isn't in the memory. Two of each, with four choices or "nothing on record settles this".
- A "perfect" setup had level 4 records without mistakes, to tell losses in saving from losses in use.
- The memory was a stand-in with finch's search rules, not finch itself.
- 516 sessions, $0.34.

**How the sweet spot was decided, before the run:** a right answer is worth 20,000 tokens, and a saved bug is used 2.5 times. A level is a clear winner if it is best in at least 90% of 10,000 resamples of the projects.

### Graph

![Right answers by level of detail, with the extra tokens for each](graphs/1-detail.png)

**How to read it:** go right to save more about each bug, and up for more right answers. The last row is the overhead for each task.

**What it shows:** right answers climb from 20% to 98% at level 4. The big cost is saving anything at all, about 3,900 tokens. All the detail after that adds about 900. The whole conversation costs more and does no better.

### Results

**The sweet spot is level 4: every field that finch has.** It was best in 99% of resamples. The climb didn't flatten before it, as we had expected: failed tries added more than the cause did.

| Level | Right | Overhead for each task | Value left |
|---|---|---|---|
| 0 nothing | 20% | 0 | 4,000 |
| 1 fix | 53% | 3,900 | 6,800 |
| 2 + cause | 58% | 3,800 | 7,800 |
| 3 + failed tries | 87% | 4,600 | 12,800 |
| **4 + rejected ideas** | **98%** | **4,700** | **14,900** |
| 5 whole conversation | 95% | 6,100 | 12,900 |
| perfect records | 100% | 2,900, saving not counted | |

| Step | Right answers | Overhead |
|---|---|---|
| Nothing to fix | +33 points (+25 to +42) | +3,900 (+3,700 to +4,100) |
| + cause | +5 (-6 to +16) | 0 (-300 to +300) |
| + failed tries | +28 (+20 to +36) | +700 (+300 to +1,100) |
| + rejected ideas | +12 (+7 to +16) | +200 (-300 to +700) |
| Whole conversation instead | -3 (-12 to +5) | +1,400 (+400 to +2,400) |

- **Detail is cheap.** Failed tries are worth saving if 1 task in 27 needs them, and rejected ideas if 1 in 81 does.
- **The cause added little that can be shown.** The fix alone gave it away in 8 of the 12 tasks that asked for it. It cost nothing measurable either.
- **Claude saves well when told exactly what goes where:** 98% against 100% with perfect records. Without that, it put everything in the error and the fix.

### How far to trust it

- **Half the tasks needed a detail that was put there for them**, so more detail was bound to help. What the test really measures is what detail costs. The "1 in 27" and "1 in 81" don't depend on that mix.
- **The best level depends on two guesses.** If a bug is used 2.5 times, level 4 is best from 10,000 tokens a right answer, and saving nothing up to 5,000. At 20,000, level 4 beats saving nothing once a bug is used about 0.35 times.
- **For bugs used once or less, the whole conversation can come out best. Don't read that as advice.** It does because these were only about 6,000 characters long. At 5 times that length, it never wins.
- **Level 4 is the most that finch has fields for.** More fields might still pay.
- At level 3, the reason for a rejected idea had slipped into 4 of 24 records, so level 3 looks slightly better than it is.

### Changes to the plan

- The run stopped after 375 tasks, when Claude Code updated itself, and went on with the other 45.
- The first graphs were designed on practice data, after saving had started. This simpler one replaced them on 2026-12-30.

---

## 2. Should agents share a memory?

### Hypothesis

**Agents that share a memory of bugs solve repeat bugs with less work than agents that each keep their own.**

**Why we expected it:** what helped most in the test above was knowing which fixes had already failed. An agent on its own has to find that out again, even if a teammate already has.

**Why it might have been wrong:** a shared memory is bigger, so more of what a search finds is irrelevant. A bug can look like a teammate's and have another cause. And saving costs something every time, while most bugs may never come back.

**What would have proved it wrong**, either of:

- On bugs that a teammate has met, the interval for the tokens saved includes 0.
- Sharing solves fewer bugs overall, by more than 5 points.

### The test

A team is five agents who take turns on one made-up codebase. Each meets 5 bugs. An agent gets the error, 8 changes it could make, and 5 tries. Which change works is drawn by lot, so it can't be worked out from general knowledge. Then it saves what it learned, with every field. The memory is finch itself, with the server from [`fix/save-debug-fields`](https://github.com/krishnakorambil-11/finch/tree/fix/save-debug-fields) (`29382df`), which has the changes that the test of detail led to.

| Setup | What an agent can search |
|---|---|
| None | Nothing |
| Own | What it saved itself |
| Pair | That, and what one teammate saved |
| Team | What all five agents saved |
| Everything | That, and 100 bugs from other codebases, which is how finch is used now |
| Perfect search | Team, but the right record is handed over. Not a real option: it shows what searching costs |

| Kind of bug | For each team | What it tests |
|---|---|---|
| Common: 2 causes, each met once by all five agents | 10 | Is the fifth agent better off than the first? |
| Shared by two: 2 causes, each met by two agents | 4 | Does it matter how widely we share? |
| Own repeat: 2 causes, each met twice by one agent | 4 | Does a private memory help at all? |
| Lookalike: the error of an earlier bug, with another cause | 4 | Does sharing mislead? |
| New | 3 | What does searching for nothing cost? |

A repeat has the same cause, but in another part of the code and described differently. Otherwise sharing would win by design.

12 teams × 25 bugs × 6 setups = 1,800 sessions, $3.43. None failed or ran out of turns.

### Results

| Setup | Bugs solved | Tries | Tokens for each bug | Value left at 20,000 a solved bug |
|---|---|---|---|---|
| **None** | 60% | 3.7 | 7,400 | **+4,500** |
| Own | 63% | 3.6 | 19,500 | -6,900 |
| Pair | 68% | 3.3 | 19,700 | -6,100 |
| Team | 75% | 3.0 | 20,200 | -5,100 |
| Everything | 77% | 2.9 | 21,300 | -5,900 |
| Perfect search | 81% | 2.5 | 14,100 | +2,100 |

**The hypothesis held, by a small margin.** Team compared with Own:

| | Difference | Would have proved it wrong |
|---|---|---|
| Tokens on bugs a teammate had met | -1,528 (-2,667 to -390) | An interval that includes 0 |
| Bugs solved overall | +12 points (+7 to +17) | More than 5 points fewer |

- **The gain in solved bugs is the larger one.** On bugs a teammate had met, Team solved 92% and Own 64%, with 1.7 fewer tries.
- **Overall it isn't cheaper.** Over all bugs, Team took 655 tokens more (-275 to +1,585). Counting solved bugs too, it came out 1,745 ahead of Own, but that could be chance (-66 to +3,556).
- **The fifth agent has it easier.** With a shared memory, the fifth agent to meet a cause took 3,258 tokens less than the first (960 to 5,556 less). The fifth agents solved 24 of 24, in 1.4 tries on average, against 62% in 3.6 tries for the first. With no memory or a private one, there was no clear difference.
- **Sharing misleads a little.** On bugs that only look like an earlier one, Team took 4,631 tokens more than Own (1,356 to 7,906), with no sign that it solved fewer. On new bugs it took 1,096 more (412 to 1,780).

**No memory was the sweet spot**, best in all 10,000 resamples. Any real memory added at least 12,000 tokens a bug, and a wrong try cost only about 500. In the test of detail above, half the tasks needed something that only the memory had. Here an agent can also guess.

Worked out afterwards: Team would equal None if each try cost about 12,700 tokens more, or if a solved bug were worth about 81,000 tokens. How many bugs come back matters too. If 4 in 10 are repeats, a shared memory wins once a try costs somewhere between 10,000 and 20,000 tokens more, or a solved bug is worth between 50,000 and 100,000. If only 1 in 10 are, it doesn't win even at 50,000 more for a try.

**Search costs more than it misses.** Perfect search came out ahead of Team by 7,181 tokens a bug (5,788 to 8,573). About 6,100 of that is less work, and only 1,100 is more bugs solved. Team searched 3.3 times for each bug.

**The test was sound:**

| Check | Result | Needed |
|---|---|---|
| Perfect search minus None, repeats solved | +40 points (+29 to +50) | Above 0 |
| First try right with no memory | 11% | At most 25% |
| Fifth agent minus first, with no memory | +376 tokens (-565 to +1,318) | An interval that includes 0 |

### How far to trust it

- We chose the mix of bugs, and don't know how many come back in real teams.
- A try is cheap here, and every bug came with a list of fixes, one of which worked.
- Bugs from other codebases were only irrelevant, never misleading.
- Agents took turns, and nobody corrected a wrong record.

### Changes to the plan

- **Practice** took three runs of one team, 450 sessions, not used again. It fixed the test, not the hypothesis: bugs with the same kind of error now share their list of changes, the changes lost their letters (agents mixed up "A failed" between bugs), agents are told not to stop early, and there are 12 teams instead of 6.
- **Added after seeing the results:** the comparisons in value, solved bugs on those a teammate had met, and what would make Team equal None.
- The graphs made for this test were removed on 2026-12-30, to keep only the main ones. What they showed is in the text.

---

## 3. What does each added agent bring?

### Hypothesis

**Each added agent lowers the number of tries it takes to solve a bug, by less each time. The tries avoided save more tokens than the extra notes cost. The hosting bill stays about the same, so from some number of agents on, sharing pays for it.**

**Why we expected it:** in the test above, agents sharing with four others needed 0.7 fewer tries for each bug, and later agents had it easier than earlier ones. In real work a try means reading code, changing it and running tests, so each one avoided should save money.

**Why it might have been wrong:** sharing did not save tokens over all bugs in that test. More notes can also mislead, and few bugs may come back.

**What would have proved it wrong**, compared with agents who each have their own finch, for up to 10 agents:

| Part | Wrong if |
|---|---|
| Performance | The interval for the tries saved includes 0 at every size |
| Tokens | The same for the cost of a bug |
| Money | The saving doesn't cover the cheapest hosting, at 100 bugs a month for each agent |

### The test

- **A group is 10 agents with 5 bugs each**, and there are 10 groups. Every group met the same 50 bugs in the same order 7 times: with no memory, and with each agent able to search the notes of 1, 2, 3, 5, 7 or 10 agents, counting itself. All 10 agents always work. Only whose notes they see changes.
- **Real tries.** Agents get a small made-up codebase, and tools to read it, change it and run its tests. The code calls an in-house library that needs one of 8 options, and which one isn't written down, so it has to be tried or known. Claude's code is checked by reading it, and is never run.
- **Every bug is worked on until it is solved**, so only the tries and the cost differ.
- **Repeats** come from a list of 20 causes that all agents share. So with 10 agents, about 6 bugs in 10 had been met before by someone, and with one agent 1 in 10.
- **Levelling off** means the smallest size with at least 90% of the largest saving in tries.
- The memory is finch itself, with the same server as in the test above.
- 3,500 sessions, $13.32. Every bug was solved, and no agent ran out of turns.

It all ran on one computer. Hosting is only priced from lists, because where finch runs doesn't change what it returns. An agent with its own finch runs it for free.

### Graph: how much better each agent gets

![Percent fewer tries than an agent alone, for 1 to 10 agents sharing](graphs/2-agents.png)

**How to read it:** go right to add agents that share their notes, and up for fewer tries on each bug than an agent alone with its own finch. A steep line means that each new agent helps a lot, and a flat one that another adds nothing.

**What it shows:** with 10 agents sharing, each needs 35% fewer tries: 2.9 for a bug instead of 4.5. From 3 to 5 agents, each new one adds about 7 points. From 7 to 10, each adds fewer than 2.

**Be careful:** the line hasn't gone flat at 10, so we don't know where it would. That depends on how often bugs come back, which we chose.

### Graph: the money saved against the hosting bill

![Dollars saved in a month for 1 to 10 agents, with two hosting prices](graphs/3-money.png)

**How to read it:** the blue line is what the whole team saves on tokens in a month by sharing one finch instead of having one each. The dashed lines are what hosting it costs. Where they cross, sharing pays for itself.

**What it shows:** the saving reaches the $6 server at 7 agents, and doesn't reach the $12 Kubernetes by 10. Two or three agents save almost nothing.

**Be careful:** at 7 agents the thin bar goes both above and below $6, so the crossing could be a bit earlier or later. The graph is an estimate: it prices Haiku's tokens as if they were Opus, and assumes 50 bugs a month for each agent.

### Results

| Agents sharing | Tries for a bug | Fewer than alone | Solved at the first try | Tokens for a bug | Of those, reading notes |
|---|---|---|---|---|---|
| No memory | 4.88 | | 10% | 23,300 | 0 |
| 1, alone | 4.53 | | 18% | 36,200 | 500 |
| 2 | 4.28 | 6% (3 to 8) | 23% | 35,700 | 700 |
| 3 | 4.08 | 10% (5 to 14) | 27% | 35,100 | 900 |
| 5 | 3.43 | 24% (17 to 30) | 38% | 32,500 | 1,200 |
| 7 | 3.14 | 30% (26 to 35) | 43% | 31,200 | 1,400 |
| 10 | 2.93 | 35% (32 to 38) | 49% | 30,700 | 1,700 |

**Performance: held, at every size.** The tries saved go from 0.25 (0.15 to 0.35) with 2 agents to 1.60 (1.43 to 1.76) with 10. "By less each time" holds only from 5 agents on. By our rule it doesn't level off before 10, the largest size tested: 7 agents get 87% of the saving that 10 do.

**Tokens: held, from 3 agents.** Compared with an agent alone, 3 agents save 1,100 tokens a bug (250 to 1,950), and 10 save 5,500 (4,200 to 6,800). With 2, it could be chance. **All of the gain comes from bugs a teammate had met:** with 10 agents, those took 3.1 fewer tries and 12,500 fewer tokens. Bugs that nobody had met took 3,100 *more* tokens (1,700 to 4,500), and no fewer tries.

**Money: held for a small server, at Opus prices.** Agents needed before the saving covers the hosting:

| Hosting for a month | 10 bugs a month each | 25 | 50 | 100 |
|---|---|---|---|---|
| One small server, $6 | Not by 10 | Not by 10 | **7** | 5 |
| Cheap Kubernetes, $12 | Not by 10 | Not by 10 | Not by 10 | 7 |
| Kubernetes on Amazon, $73 | Not by 10 | Not by 10 | Not by 10 | Not by 10 |

- At 50 bugs each, 7 agents save $6.08 a month ($4.61 to $7.55). 10 agents save $9.58 ($7.17 to $11.99), which is clear of $6 but just short of $12.
- **At Haiku's own prices, sharing never pays for hosting.** 10 agents with 50 bugs each save $0.29 a month.

**No memory is the cheapest.** It needed the most tries, but 12,900 fewer tokens for a bug than an agent alone with finch, and 7,400 fewer (5,700 to 9,100) than one sharing with nine others. For 10 agents with 50 bugs each, dropping finch would save about $24 a month at Opus prices, against $9.58 for sharing it. So sharing pays for hosting only for a team that wants a memory anyway. Reading notes is a small part of what a memory costs. The rest comes with using it: finch's instructions and tools, searching and saving.

Worked out afterwards: 10 agents sharing need about 2 tries fewer than agents with no memory, so sharing would break even if each try cost about 3,800 tokens more than here. Real tries may well cost that, but we haven't measured it.

### Prices, checked 2026-12-30

finch is one process with one folder, so it needs one machine however many agents connect. Backups, storage and people's time are left out.

| Where | Cost a month | Made up of |
|---|---|---|
| One small server | $6 | [DigitalOcean, 1 GB](https://www.digitalocean.com/pricing/droplets) |
| Cheap Kubernetes | from $12 | [DigitalOcean](https://www.digitalocean.com/pricing/kubernetes): free control plane, one machine |
| Kubernetes on Amazon | $73 and a machine | [EKS](https://aws.amazon.com/eks/pricing/): $0.10 an hour for the cluster |

Google charges the same $0.10 an hour, but [a monthly credit of $74.40](https://cloud.google.com/kubernetes-engine/pricing) covers one cluster, leaving the machine. finch used at most 89 MB with all 3,000 notes from this test, on Windows, so 1 GB looks like plenty.

Tokens, for each million, from [Anthropic's list](https://platform.claude.com/docs/en/about-claude/pricing):

| Model | Read | Written | Read again from the cache |
|---|---|---|---|
| Haiku 5.5, prompts up to 100,000 tokens | $0.10 | $0.50 | $0.01 |
| Opus 5.6 | $4 | $20 | $0.20 |

New tokens are counted at the price of writing them to the cache, which is a quarter more than reading.

### How far to trust it

- **Bugs a month, and how often they come back, are our choices.** The second also decides where the gain levels off.
- **Every bug has the same kind of fix**, one of 8 options, so a note about it is easy to use again. In real code, notes help less directly.
- **The money is an estimate.** Opus would use a different number of tokens, and might need fewer tries.
- Our count of the cost is about 8% below what Claude Code reports, the same for every size, so savings are slightly understated.
- **finch can't be hosted for a team yet.** It has no logins or secure connection, and only accepts connections from its own computer. Building that isn't counted.
- Agents take turns, so many writing at once isn't tested.
- People on a flat subscription don't pay for each token.

### Changes to the plan, and what went wrong

- **Practice** took two runs of one group, 700 sessions, not used again. In the first, 9 of 350 agents gave up, because one option sounded dangerous. The options are now harmless, and in the second run all were solved.
- **The run was interrupted twice.** The computer went to sleep once, which stopped 5 sessions. Later, finch didn't start for 2 sessions, and we don't know why. Those 7 weren't counted. They were run again with the same settings, before any scores had been looked at.
- Only the break-even price of a try, and what no memory would save in a month, were added after seeing the results.

---

## 4. Do causes work better as a graph?

This and the next were the first tests, on 2026-12-24.

### Hypothesis

**An agent answers better when it can follow recorded causes as a graph than when it reads the same causes as text.** Others have used cause links to find outdated memories ([1](https://arxiv.org/abs/2610.25123), [2](https://arxiv.org/abs/2610.05732), [3](https://arxiv.org/abs/2611.35443), [4](https://github.com/JingxuanC/causal-memory)). We hadn't found a test against exactly the same causes as text.

**What we asked for:** a lead of at least 10 points on questions with two or more steps from cause to effect, without losing more than 5 points on plain lookups.

### The test

4 made-up projects, two of 30 facts and two of 300, with 10 questions each: why do we do X, what loses its reason if X goes, which decisions have lost their reason, is it safe to drop X, what does X say, and one with no recorded reason. The records were perfect. Three setups: no causes, causes written as text, and the same causes with tools that follow them. 120 sessions, about $0.18.

### Results

The score is F1, where 1.00 is perfect.

| Setup | Score, 30 facts | Score, 300 facts | Tool calls | Tokens, not weighted |
|---|---|---|---|---|
| No causes | 0.35 | 0.40 | 10.2 | 13,888 |
| Text | 0.95 | 1.00 (rounded up) | 15.8 | 33,012 |
| Graph | 1.00 | 1.00 | 2.3 | 6,931 |

- **The hypothesis failed.** On the 12 questions with two or more steps, Text and Graph both got every one right, so the lead was 0.
- **The graph took less work:** 3.4 times fewer tokens on those questions.
- **Writing causes down helps a lot.** Text beat No causes by 0.60 (0.47 to 0.73). Without causes, no "why" question was answered right.
- **A token limit would favor the graph.** It gets 90% of its full score with about 8,000 tokens a question, and Text with about 50,000. The number for Text is rough: aiming for 80% or 95% moves it to 27,000 or 74,000.

### How far to trust it

- Text was nearly perfect, so the test had almost no room to show that a graph is better.
- Every cause was recorded perfectly. Real notes aren't like that.
- The limits were written first but committed together with the results, so the history can't prove it.

---

## 5. Can Claude record causes itself?

### Hypothesis

**Claude misses some causes, mostly when cause and effect come up in different conversations, but doesn't make any up.** [Earlier work](https://arxiv.org/abs/2610.25123) had found that. We asked for at least 80% of causes found, 90% of recorded ones right, and a score of at least 0.90 on questions answered from the records.

### The test

Claude read 6 made-up conversations for each of 4 projects, and saved the facts and their causes, either as links to other facts or in words. Causes were told outright, loosely, by reference ("same reason as Z"), or in an earlier or later conversation. Some reasons were false on purpose. New sessions then answered 10 questions for each project from what was saved. 168 sessions, about $0.32.

### Results

| | Asked for | Links | Words |
|---|---|---|---|
| Facts found | | 120 of 120 | 120 of 120 |
| Causes found | 80% | **68%** (97 of 143) | can't be scored by code |
| Recorded causes that are right | 90% | **76%** (97 of 127) | can't be scored by code |
| False reasons recorded | | 0 | |
| Score on the questions | 0.90 | **0.69** | **0.69** |

With perfect records, the same questions scored 1.00.

**The hypothesis was partly right.** Claude did miss causes across conversations, and never recorded a false reason. But 30 of its 127 links pointed to the wrong place, which we hadn't expected.

- **What went wrong:** all 30 wrong links had a duplicate fact at one end. Claude often didn't see that "the tag editor's log setting" was the fact it had saved as "the tag editor keeps logs until the disk fills", so it saved a second one. Search matches whole words, as in finch, which is one likely reason.
- **Timing matters.** Claude found 88% of causes told in the same conversation, and 64% of the others. "Same reason as Z" was found 2 times in 9.
- **Links pay off after about 8 questions** about a project (5 to 21). They cost 66% more tokens to record, and each question then took 48% fewer.

### How far to trust it

- With 4 projects, the margins are wide: causes found, 55% to 82% averaged by project. Links minus Words is -0.01 (-0.33 to +0.32), so we can't say that they are equally good.
- **The conversations aren't like real ones.** In 83% of cases the cause was told in another conversation than its effect. If 80% had been told in the same one, the same rates would give 83%, above what we asked for.
- One project was used for practice, to fix unfair wording, and isn't counted.

---

## What it means for finch

1. **Keep every field, and have Claude fill them all in.** `save_debug` never asked for rejected ideas, which took right answers from 87% to 98% in the test of detail. It now asks for them, says what belongs in each field, and accepts lists that Claude writes as text. That came from the [`fix/save-debug-fields`](https://github.com/krishnakorambil-11/finch/tree/fix/save-debug-fields) branch, and is in `main` since 2026-12-30.
2. **Share the memory.** Agents with a shared one need fewer tries and solve more.
3. **Make it cheaper before making it smarter.** Fewer searches and shorter records would help more than better matching. None of the ways to do that has been tested.
4. **Use it where a wrong try is expensive.** For bugs fixed in a few cheap guesses, it isn't worth its tokens.
5. **Don't build a cause graph into the engine.** Its case was better answers. Keep the `cause` field as it is.
6. **Help Claude recognise what it has already saved**, for example by showing similar records before it saves a new one. Not tested.

## What hasn't been tested

- Real conversations and real bugs. This is the biggest gap.
- A larger model.
- Whether Claude remembers to save and search while busy. In every test it was told to.
- Many agents writing at the same time.
- More than 10 agents.

## Rules for every test

- **Start from a hypothesis.** Write down what we expect, why, why it might be wrong, and which result would prove it wrong. If there is no reason to expect a difference, don't run it.
- Commit the question, limits and analysis alone, before any session runs. List any change of plan with the results.
- Give a margin of error for each main result, with projects as the unit. Choose the number of projects from the smallest difference that would change a decision.
- Look for the sweet spot: try one setting at four or more levels, starting from none, and compare the score with the overhead. Count the cost of recording as well as of asking.
- Test the test: include a case with a known difference, and check that it shows up.
- Practice on projects that aren't used again.
- Runs use Claude usage, so they are started by hand, never in CI.

The plans were committed before their runs: detail in `50eaaad`, sharing in `56ab40b`, and added agents in `376bf09`.

## Files, and how to run it

- `graphs/`: the three graphs.
- `results/`: every session's outcome and settings, and for most tests what the memories held: `detail/`, `sharing/`, `agents/`, `graph/` and `recording/`.
- `causal/`: the code that makes test projects, runs Claude sessions and scores answers.
- `tests/`: tests of that code. They start no Claude sessions.
- `data/`: working files, not in git.

Nothing in `src/` or `server/` depends on this folder.

```sh
pip install -r server/requirements.txt -r research/requirements.txt
python -m pytest -q research/tests
```

One test runs finch itself. It is skipped unless `FINCH_FOLDER` names a folder with `finch_server.py` and the `finch_engine` module, built as in [CLAUDE.md](../CLAUDE.md).

Score the saved results and draw the graphs again:

```sh
python research/causal/report_detail.py research/results/detail
python research/causal/report_team.py research/results/sharing
python research/causal/report_hosting.py research/results/agents
python research/causal/report.py research/results/graph
python research/causal/chart_detail.py research/results/detail research/graphs
python research/causal/chart_hosting.py research/results/agents research/graphs
```

The recording test also needs its projects, which can be made again:

```sh
python research/causal/generate.py --projects 4 --size 30 --seed 3 --out research/data/recording-3
python research/causal/report_recording.py research/data/recording-3 research/results/recording
python research/causal/sweet_spot.py research/data/recording-3
```

Run a test again. Each says what it would start, and needs `--yes` to start it, which uses Claude usage. `--finch` is the same folder as for `FINCH_FOLDER`:

```sh
python research/causal/detail.py --out research/data/detail
python research/causal/team.py --finch research/data/finch --out research/data/team
python research/causal/hosting.py --finch research/data/finch --out research/data/hosting --crews 10
python research/causal/record.py --projects research/data/recording-3 --out research/data/recorded-3
```

The projects of the graph test need the code as it was at commit `3374144`, as its lookup questions were changed after it.
