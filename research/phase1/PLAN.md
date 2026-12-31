# Phase 1: how much detail is worth saving?

> **Written on 2026-12-25 and committed before any real session ran.** Results go under "Results" at the end. Nothing above that is edited afterwards; changes of plan are listed there.

**Question:** as Claude saves bugs in more detail, how much better do later sessions do, how much overhead does it add, and where is the sweet spot?

Phase 1 was first narrowed to [whether a cause graph beats text](GRAPH.md) and [whether Claude records causes correctly](RECORDING.md). Those tests stand, but neither turned detail up step by step.

```sh
pip install -r server/requirements.txt -r research/requirements.txt
# Say what would run. Add --yes to start it, which uses Claude usage
python research/causal/detail.py --out research/data/detail
python research/causal/report_detail.py research/data/detail
```

## The dial

The levels are the fields of finch's `save_debug`, added one at a time.

| Level | What is saved |
|---|---|
| 0 | Nothing |
| 1 | The error and the fix |
| 2 | + the cause |
| 3 | + what was tried and didn't work |
| 4 | + ideas that were turned down, and why |
| 5 | The whole conversation instead, saved without Claude's work |

Also **perfect**: level 4 without mistakes, to tell losses in saving from losses in use.

## What happens

- **6 projects of 4 bugs.** Claude reads the conversation in which each bug was found and fixed, and saves it, once at each of levels 1 to 4. 12 other bugs, saved without mistakes, are in the memory already.
- **10 tasks for each project**, each in a new session: what fixed it (2), what would show it's the same cause (2), what to try when that fix is gone (2), what would make a rejected idea possible (2), and a bug that isn't in the memory (2). Four choices, or "nothing on record settles this".
- 96 saving and 420 task sessions, with Claude Haiku 5.5. About $0.40 at list prices.

Scored by code: the share of right answers.

**Overhead** is in tokens as priced: written ones count as 5, ones sent again in the same session as 0.1. For each task it is what the task took beyond level 0, plus its share of saving the bug. Saving doesn't count the first reading of the conversation, which Claude has in front of it anyway.

## How the sweet spot is decided

Net value = right answers × what one is worth − overhead. This is the net benefit used [in health economics](https://www.ncbi.nlm.nih.gov/books/NBK436886/) to choose between treatments. Dividing score by overhead instead would favor the cheapest level, however bad its answers.

- **A right answer is worth 20,000 tokens**: 5 points of score for every 1,000 tokens. That is a judgment, so the sweet spot is also shown for 1,000 to 100,000.
- **A saved bug is used 2.5 times**, as in the test. Nobody knows the real number, so 0.1 to 10 are shown too.
- **The sweet spot** is the level with the highest net value. It is **clear** if it is best in at least 90% of 10,000 resamples of the projects. If not, all levels best in at least 10% are named, and the cheapest of them is preferred.
- **Each step** is reported with a 95% t interval over projects.
- **How often a detail must matter** to be worth its overhead: the share of tasks which need it at which it breaks even.
- **Level 5 depends on length.** Real conversations are far longer than these (about 6,000 characters). Assuming its extra overhead over level 4 grows with length, the report gives the length at which it stops being worth it.

**The test counts only if** perfect records score at least 0.90 and level 0 gets no more than the 2 in 10 tasks about unknown bugs.

**What it decides:** which fields finch tells Claude to fill in. If level 5 wins at realistic lengths, whether to keep conversations.

**Expected:** a climb that flattens, best at level 3 or 4.

## Checks made before this plan

- **Nobody can guess the answers.** At first Claude, with no memory, got 89 of 112 right, as the true causes sounded truer. Parts are now dealt by lot: which cause was the true one, with the fix that goes with it, and which reason ruled an idea out. It then guessed 22 of 112, where luck gives 28.
- **Four practice runs** on a project that isn't in the test fixed contradictory stories, unclear questions, a failing tool field, and **Claude putting details in fields that don't ask for them**. Told only to save the bug with an error and a fix, it wrote the cause, the failed tries and the rejected idea into those two. The saving prompt now forbids it, and the report counts what still leaks.

## Known limits

- **Each detail has tasks that need it**, two in ten. So that detail helps is built in. What isn't: whether Claude saves it and finds it again, what it costs, and how often it must matter to pay off. The sweet spot depends on this mix, so results are also shown for each kind of task.
- **The fix often gives the cause away**, since the two go together. That is common in real bugs too, but it lowers the value of a cause here.
- Made-up conversations, from a template, and tidier than real ones. One small model. 6 projects.
- Claude was told to save and to look. Whether it remembers to wasn't tested.
- Choosing an answer is easier than fixing a bug.

## Results

Run on 2026-12-25: 516 sessions, $0.34 at list prices, every answer readable. **The sweet spot is level 4: the error, fix, cause, failed tries and rejected ideas.** It was best in 99% of resamples, so by the rule above it is clear.

![Right answers by level of detail, with the extra tokens for each](charts/performance-by-level.png)

[How to read the graph](charts/README.md).

| Level | Right | Overhead for each task | Net value |
|---|---|---|---|
| 0 nothing | 20% | 0 | 4,000 |
| 1 fix | 53% | 3,900 | 6,800 |
| 2 + cause | 58% | 3,800 | 7,800 |
| 3 + failed tries | 87% | 4,600 | 12,800 |
| **4 + rejected ideas** | **98%** | **4,700** | **14,900** |
| 5 whole conversation | 95% | 6,100 | 12,900 |
| perfect records | 100% | 2,900, saving not counted | |

Both conditions for the test to count were met: perfect records got 100%, and level 0 only the unknown bugs.

| Step | Right answers | Overhead |
|---|---|---|
| Nothing to fix | +33 points (+25 to +42) | +3,900 (+3,700 to +4,100) |
| + cause | +5 (-6 to +16) | 0 (-300 to +300) |
| + failed tries | +28 (+20 to +36) | +700 (+300 to +1,100) |
| + rejected ideas | +12 (+7 to +16) | +200 (-300 to +700) |
| Whole conversation instead | -3 (-12 to +5) | +1,400 (+400 to +2,400) |

- **Saving anything at all is most of the overhead.** Going from nothing to a fix costs 3,900 tokens a task. All the detail after it adds about 900.
- **So detail is cheap.** Failed tries are worth saving if 1 task in 27 needs them, and rejected ideas if 1 in 81 does.
- **The cause added little that can be shown.** The fix alone gave it away in 8 of 12 tasks that asked for it, as the plan warned. It cost nothing measurable either.
- **The whole conversation cost more and wasn't better**, though it needs no work from Claude to save.
- **Claude saves well when told exactly what goes where:** 98% against 100% with perfect records.

### How far to trust it

- **The curve never flattened within finch's fields.** Level 4 is the most detail that finch has fields for, so more fields might still pay. What didn't pay was everything.
- **The 99% is only about which projects were drawn**, not about the assumptions. Half the 10 tasks need a detail that was put in the test for them. Shares like "1 in 27" don't depend on that mix.
- **Few uses change the answer.** Worked out afterwards: at 20,000 tokens a right answer, saving at level 4 pays off over saving nothing once a bug is used about 0.35 times, or one use for every three bugs saved.
- **The best level depends on two guesses**, what a right answer is worth and how often a saved bug is used. If a bug is used 2.5 times, level 4 is best from 10,000 tokens a right answer, and saving nothing up to 5,000. `report_detail.py` prints the rest.
- **For bugs used once or less, the whole conversation can come out best. Don't read that as advice.** It does because these conversations are only about 6,000 characters. Worked out afterwards: at 5 times that length, it never wins.
- The leak check found the reason for a rejected idea in 4 of 24 records at level 3. That makes level 3 look slightly better than it is.
- The other limits above still hold: made-up conversations, one small model, 6 projects.

### Changes of plan

- The run stopped after 375 tasks, when Claude Code updated itself, and went on with the other 45. All sessions used version 2.1.358.
- The chart was designed after saving had started, on practice data. On 2026-12-30 it was replaced by a simpler one, of right answers for each level. The value of each level is in the table above.

### What it means for finch

- Keep every field, and have Claude fill them all in.
- `save_debug` describes `attempts` but says nothing about `notes`. It should ask for rejected ideas and why, as this test did.
- Say what doesn't belong in each field. Without that, Claude put everything in `error` and `fix`.
- To check: in practice, Claude's calls failed when `attempts` was a list followed by another field, as it is in finch. The test used plain text for it.
- **Next:** the same on real conversations.

**Added on 2026-12-25, after saving had started but before any task had run:** the chart, `chart_detail.py`, designed on practice data alone. It shows score against overhead, net value for each level, and the best level for other assumptions. If the rule above finds no clear sweet spot, the chart says so.
