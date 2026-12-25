# Phase 1 graphs

Phase 1 asks how much detail Claude should save about a bug. More detail helps later, but it costs tokens to write and to read. The **sweet spot** is the level of detail that leaves the most value after paying for it.

**The answer: save every field finch has, but not the whole conversation.** Graphs 1 to 3 show why. Graphs 4 to 9 are from two earlier tests.

Some words used below:

- **Overhead:** the extra tokens a task costs because of the memory: searching and reading it, plus a share of the cost of saving. Tokens are weighted by price, so a written token counts as 5 read ones.
- **Level:** how much is saved. Each level adds one thing to the one before.

| Level | What is saved |
|---|---|
| 0 | Nothing |
| 1 | The error and the fix |
| 2 | + the cause |
| 3 | + what was tried and failed |
| 4 | + ideas that were rejected, and why |
| 5 | The whole conversation, instead of a record |

## How much detail is worth saving?

The main test: 6 made-up projects, with 60 tasks at each level. [Full results](../PLAN.md#results).

### 1. Score and overhead

![Right answers against overhead, one point for each level](detail-1-score-and-overhead.png)

**How to read it:** each dot is a level. Higher means more right answers, and further right means more overhead, so the top left is best. The thin bars show the margin of error. The dashed line passes through the sweet spot: a dot above it would be a better deal, and one below it is a worse deal.

**What it shows:** the big jump to the right is from saving nothing to saving anything. After that the line goes almost straight up: levels 1 to 4 go from 53% to 98% right for about 900 more tokens. The whole conversation is further right and no higher.

**The hollow dot** is level 4 with records that have no mistakes. Claude's own records did almost as well (98% against 100%). Its overhead looks low because it leaves out the cost of saving.

### 2. The sweet spot

![Value left after overhead, for each level](detail-2-sweet-spot.png)

**How to read it:** each bar is the value of the right answers minus the overhead, in thousands of tokens. The tallest bar is the sweet spot. The black dots are the 6 projects. The last row of percentages says how often that level wins when the 6 projects are drawn again at random, 10,000 times.

**What it shows:** level 4 wins, with 14.9, and wins 99% of the draws.

**Be careful:** this assumes that a right answer is worth 20,000 tokens and that each saved bug is used 2.5 times. The 99% doesn't cover those guesses. The next graph does.

### 3. Which level to pick

![The best level for different assumptions](detail-3-which-level.png)

**How to read it:** find what a right answer is worth to you along the bottom, and how often a saved bug is used up the side. The number in the box is the best level. The outlined box is the assumption used in graph 2.

**What it shows:** if right answers are worth little, save nothing (0). If saved bugs are used a few times, save every field (4).

**Be careful with the 5s:** they say to keep the whole conversation when bugs are rarely used, but only because the test conversations are short, at about 6,000 characters. If they were 5 times as long, 5 would never win.

## Earlier test: are causes better as a graph or as text?

Claude answered questions such as "what breaks if this changes?" from recorded causes. The causes were left out, written as text, or stored as links that Claude could follow (the graph). A **hop** is one step from a cause to its effect. [Full results](../results/README.md).

### 4. Score

![Scores with no causes, text and graph](graph-1-score.png)

**How to read it:** taller is better, and 1.0 is perfect. The left group is a project with 30 facts, and the right group one with 300.

**What it shows:** recording causes helps a lot. Text did about as well as the graph, and the small difference could be chance.

### 5. Tokens for each kind of question

![Tokens used by text and graph for each kind of question](graph-2-tokens.png)

**How to read it:** each row is a kind of question. The blue dot is what text used and the orange dot what the graph used. Further left is cheaper, and a longer line is a bigger saving.

**What it shows:** the graph used fewer tokens in every row, most of all for "what breaks" questions with many hops.

### 6. Score under a token limit

![Score by how many tokens a question may use](graph-3-token-limit.png)

**How to read it:** pick a token limit along the bottom, and the line's height is the score if a question could use no more than that. Each dot marks where a line reaches 90% of its best score. After it, more tokens buy little.

**What it shows:** the graph gets there at about 8,000 tokens and text at about 50,000. The text dot is rough: aiming for 80% or 95% instead moves it to 27,000 or 74,000.

## Earlier test: can Claude record causes itself?

Graphs 4 to 6 used perfect records. Here Claude wrote the records from made-up conversations.

### 7. Causes found

![Share of causes that Claude linked correctly](recording-1-causes.png)

**How to read it:** each bar is the share of true causes that Claude linked correctly. The dashed line is the 80% target. The top bar is all causes. The others split them by when the cause was mentioned, and by how it was worded.

**What it shows:** Claude found 68%, short of the target. It did best when the cause came up in the same conversation. "Same reason as Z" was hardest, but there were only 9 of those.

### 8. Score from Claude's records

![Scores with perfect records and with Claude's records](recording-2-score.png)

**How to read it:** taller is better. The gray bar uses perfect records and the blue bars use Claude's. Dots are the 4 projects.

**What it shows:** mistakes in the records bring the score down from 1.00 to 0.69. Links and words came out the same, but the projects vary too much to rule out a real difference.

### 9. When links pay off

![Total tokens by number of questions asked, for links and words](recording-3-payback.png)

**How to read it:** each line is the total tokens spent so far. It starts at the cost of recording and rises with each question asked. Lower is cheaper.

**What it shows:** links cost more to record but less for each question, so they become cheaper after about 8 separate questions. That is only about cost: Claude doesn't get better with each question. It ranged from 5 to 21 between projects.

## Limits

All of this used made-up projects and one small model, Claude Haiku 5.5. In the main test, half the tasks needed a detail that was put there for them, so more detail was bound to help. What it really measures is what detail costs, and how rarely it must matter to be worth it.

## Draw them again

Graphs 1 to 3:

```sh
python research/causal/chart_detail.py research/phase1/results/detail
```

Graphs 4 to 9 need the recording test's data, which [RECORDING.md](../RECORDING.md) says how to make:

```sh
python research/causal/charts.py research/data/recording-3
python research/causal/sweet_spot.py research/data/recording-3
```
