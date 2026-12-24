# Phase 1 results

2026-12-24. Claude Haiku 5.5, made-up projects, 288 sessions in the two tests, about $0.50 at list prices.

1. **A cause graph didn't give better answers than the same causes written as text.** It took less work.
2. **Claude didn't record causes well enough for either to be relied on.** Fixing that matters more than how causes are stored.

![Four charts: scores and tokens for graph and text, and how well Claude records causes](phase1.png)

## Test 1: graph against text, with perfect records

In [the pilot](pilot/README.md), Text scored 0.97 and Graph 1.00. On questions 2 or more hops deep both got all 12 right, against a target of a 10-point lead. Graph used 3.4 times fewer tokens on those.

## Test 2: Claude keeps the records

[RECORDING.md](../RECORDING.md) has the design. Claude read 6 conversations for each of 4 projects, then new sessions answered 40 questions from what it saved.

| | Target | Links | Words |
|---|---|---|---|
| Facts found | | 120 of 120 | 120 of 120 |
| Causes found | 80% | **68%** (97 of 143) | can't be scored by code |
| Recorded causes that are right | 90% | **76%** (97 of 127) | can't be scored by code |
| False reasons recorded | | 0 | |
| Score on the questions | at least 0.90 | **0.69** | **0.69** |

With perfect records, the same questions scored 1.00. Causes found ranged from 59% to 79% between projects.

**What went wrong.** All 30 wrong links had a duplicate fact at one end. Claude had saved "The tag editor keeps logs until the disk fills". When someone later said "the tag editor's log setting", it often didn't see that they were the same, saved a second fact and linked to that. Of the 46 causes missed, 32 were saved this way and 14 were not saved at all. That count comes from matching words, then reading each one.

One likely reason is that search matches whole words, as in finch: "log setting" doesn't find "keeps logs".

- **Timing matters.** Claude found 88% of causes told in the same conversation, and 64% of those told across conversations. [Earlier work](https://arxiv.org/abs/2610.25123) saw the same drop.
- **"Same reason as Z"** was found 2 times in 9.
- **No false reason was ever recorded** as a link, though people named several.

## What it means for finch

By the rules set in advance:
- **Don't build the C++ `facts` layer.** Its case was better answers.
- **Don't add linked causes yet.** They missed both limits, and answered no better than words. Keep the `cause` field as it is.
- **Next to try:** help Claude recognise a fact it already has, for example by showing it similar saved facts before it saves a new one.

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
python research/causal/report_recording.py research/data/recording-3 research/results/recording
python research/causal/charts.py research/data/recording-3
```

The pilot's projects need the code as it was at commit f6aed9e, as the lookup questions were changed after it.
