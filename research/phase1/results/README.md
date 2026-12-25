# Phase 1: results of the first two tests

The main test came later: [how much detail is worth saving](../PLAN.md#results).

2026-12-24. Claude Haiku 5.5, made-up projects, 288 sessions in the two tests, about $0.50 at list prices.

1. **A cause graph didn't give better answers than the same causes written as text.** It took less work.
2. **On our made-up conversations, Claude didn't record causes well enough for either to be relied on.** They differ from real ones in ways that change the score, so 68% isn't an estimate for real use: see [How realistic is this?](#how-realistic-is-this)

[The graphs, and how to read each one](../charts/README.md).

## Test 1: graph against text, with perfect records

In [the pilot](pilot/README.md), Text scored 0.97 and Graph 1.00. On questions 2 or more hops deep both got all 12 right, against a target of a 10-point lead. Graph used 3.4 times fewer tokens on those.

![Scores with no causes, text and graph](../charts/graph-1-score.png)

![Tokens used by text and graph for each kind of question](../charts/graph-2-tokens.png)

## Test 2: Claude keeps the records

[RECORDING.md](../RECORDING.md) has the design. Claude read 6 conversations for each of 4 projects, then new sessions answered 40 questions from what it saved.

| | Target | Links | Words |
|---|---|---|---|
| Facts found | | 120 of 120 | 120 of 120 |
| Causes found | 80% | **68%** (97 of 143) | can't be scored by code |
| Recorded causes that are right | 90% | **76%** (97 of 127) | can't be scored by code |
| False reasons recorded | | 0 | |
| Score on the questions | at least 0.90 | **0.69** | **0.69** |

![Share of causes that Claude linked correctly](../charts/recording-1-causes.png)

![Scores with perfect records and with Claude's records](../charts/recording-2-score.png)

With perfect records, the same questions scored 1.00. Causes found ranged from 59% to 79% between projects.

**What went wrong.** All 30 wrong links had a duplicate fact at one end. Claude had saved "The tag editor keeps logs until the disk fills". When someone later said "the tag editor's log setting", it often didn't see that they were the same, saved a second fact and linked to that. Of the 46 causes missed, 32 were saved this way and 14 were not saved at all. That count comes from matching words, then reading each one.

One likely reason is that search matches whole words, as in finch: "log setting" doesn't find "keeps logs".

- **Timing matters.** Claude found 88% of causes told in the same conversation, and 64% of those told across conversations. [Earlier work](https://arxiv.org/abs/2610.25123) saw the same drop.
- **"Same reason as Z"** was found 2 times in 9.
- **No false reason was ever recorded** as a link, though people named several.

## How much overhead is worth it?

![Score by how many tokens a question may use](../charts/graph-3-token-limit.png)

**Asking (Test 1).** The sweet spot is the smallest token limit that gives 90% of a setup's full score. A question that needed more counts as 0.

| | Sweet spot | Score there | Full score |
|---|---|---|---|
| Graph | about 8,000 tokens | 0.90 | 1.00 |
| Text | about 50,000 tokens | 0.90 | 0.97 |
| No causes | about 12,000 tokens | 0.35 | 0.38 |

![Total tokens by number of questions asked, for links and words](../charts/recording-3-payback.png)

**Recording (Test 2).** Saving causes as links took 66% more tokens than saving them in words, and each question then took 48% fewer. So links pay off after about 8 questions about a project of 30 facts, and after 5 to 21 in single projects.

- **Two different tests.** Links had only search and read, not the graph tools, so the second chart isn't about Graph.
- **The 90% was chosen after seeing the data.** For shares from 80% to 95%, Graph stays at 8,000 to 9,000 tokens, but Text moves between 27,000 and 74,000.
- **The limit is worked out afterwards.** Claude wasn't told about one, and might answer differently if it were.
- **What recording causes costs at all wasn't measured.** That needs a setup which records facts without causes.
- Tokens count cached input in full. At list prices links pay off after about 3 questions.
- These are comparisons of a few designs. Finding the best amount of overhead needs one setting tried at several levels.

## What it means for finch

By the rules set in advance:
- **Don't build the C++ `facts` layer.** Its case was better answers.
- **Don't add linked causes yet.** They missed both limits, and we have no evidence that they answer better than words. Keep the `cause` field as it is.
- **Next to try:** help Claude recognise a fact it already has, for example by showing it similar saved facts before it saves a new one.

## How sure are these numbers?

Added afterwards. Questions about one project share its facts, so the project is the unit, and there are only 4 in each test. These are 95% t intervals over projects. With 4 they are rough.

| | Average | 95% interval |
|---|---|---|
| Test 1: Graph minus Text | +0.03 | -0.05 to +0.11 |
| Test 1: Text minus No causes | +0.60 | +0.47 to +0.73 |
| Test 2: Perfect minus Links | +0.31 | +0.09 to +0.53 |
| Test 2: Links minus Words | -0.01 | **-0.33 to +0.32** |
| Test 2: causes found, averaged by project | 68% | **55% to 82%** |

- **Solid:** writing causes down helps, and imperfect records hurt.
- **Not shown:** that links and words are equally good. The equal averages hide projects that differ by up to 0.26 either way.
- **Not certain:** that Claude is below the 80% target. It scored below it, but the interval includes it.

The limits for Test 2 were committed before its sessions ran. Those for Test 1 were written first but committed together with its results, so the history can't prove it.

## How realistic is this?

Checked afterwards, against published work and finch's own commits. The method holds up better than the data.

**In line with common practice:** made-up data with known answers, questions across several sessions, and questions with no answer, as in [LongMemEval](https://arxiv.org/abs/2410.10813). Scoring by code avoids the bias of using a model as judge.

**Not like real use:**

| | Here | In practice |
|---|---|---|
| Where a cause is told | 83% in another conversation than the effect (a side effect of how causes were drawn) | Unknown. finch's commits mostly give the reason in the same message, but commits are written to stand alone |
| Wording | "Because" and its like most often | finch's commits: ", so" 29 times, "because" 3 |
| Whether a reason is given | For most decisions | [About half](https://arxiv.org/abs/2604.10345) of 63 commits studied had no stated need in any linked document. [Another project](https://arxiv.org/abs/2403.18832) had reasons in 99% |
| Chains | Random, up to 6 steps | Not measured. Probably shorter, and they make sense |
| Conversations | About 1,000 characters, one fact a line | Long, with code, corrections and changes of mind |
| Saving a fact | Claude must find similar ones by exact words, as in finch | [Mem0](https://arxiv.org/abs/2504.19413) looks up facts with a similar meaning first, which targets our main error |

**The first row changes the result.** Claude found 88% of causes told in the same conversation and 64% of the others. If 80% had been told in the same conversation, those rates would give 83%, above the target. Only 24 causes were of that kind, so this is rough.

**What still stands:** Test 1. Long chains favour the graph, and it still gave no better answers, so shorter real ones are unlikely to change that. The duplicate-fact problem is real for a memory that searches by exact words, but how often it happens in real use isn't known.

Groups here have 4 to 20 questions. [ConvoMem](https://arxiv.org/abs/2511.10523) calls fewer than 100 for each category unreliable.

## Limits

- **One small model.** A larger one may record much better. This is the biggest open question.
- **Made-up projects and conversations**, written from templates. The names people use for facts were chosen by us, and they cause most of the errors.
- **Real conversations haven't been tested.**
- **Few projects:** 4 in each test, so differences of a few points mean nothing. Links and Words can't be told apart here.
- Claude was told to record. Whether it remembers to, while busy, wasn't tested.

## Files

`pilot/` and `recording/` have every reply and the conditions; `recording/stores/` has the memories Claude wrote. To score and chart the second test again:

```sh
pip install -r server/requirements.txt -r research/requirements.txt
python research/causal/generate.py --projects 4 --size 30 --seed 3 --out research/data/recording-3
python research/causal/report_recording.py research/data/recording-3 research/phase1/results/recording
python research/causal/charts.py research/data/recording-3
python research/causal/sweet_spot.py research/data/recording-3
```

The pilot's projects need the code as it was at commit 3374144, as the lookup questions were changed after it.
