# Pilot: graph against text

2026-12-24. 120 sessions of Claude Haiku 5.5: 4 made-up projects (2 of 30 facts, 2 of 300), 10 questions each, 3 setups. [The plan](../../GRAPH.md) explains the setups and scoring.

**Following causes as a graph didn't make the answers better on multi-step questions. It made them cheaper.**

| Setup | F1, 30 facts | F1, 300 facts | Tool calls | Tokens |
|---|---|---|---|---|
| None | 0.35 | 0.40 | 10.2 | 13,888 |
| Text | 0.95 | 1.00 (rounded up) | 15.8 | 33,012 |
| Graph | 1.00 | 1.00 | 2.3 | 6,931 |

Calls and tokens are averages for each session, over both sizes.

- **The rule set in advance wasn't met.** It asked for a lead of 10 points on questions 2 or more hops deep. Text and Graph both got all 12 exactly right, so the lead was 0.
- **The check on the test itself failed too.** Text was meant to be neither near 0 nor near 1, and it was near 1. So this test can't show how much better a graph could be, only that Text left it almost no room.
- **Text made two mistakes.** It missed 5 of 30 orphans in one answer. In the other it found the right fact and then answered with none, because the question was badly put: it asked how a component caches results when the fact says that it doesn't.
- **Without causes, no "why" or "what loses its reason" question was answered right.**

## Cost

- On the 12 questions 2 or more hops deep, Graph used 7,722 tokens on average and Text 26,370: 3.4 times fewer.
- Finding every orphan among 300 facts took Text 130 and 168 tool calls, and Graph 1. These two sessions raise Text's average a lot. By the median, Graph used 1.5 times fewer tokens with 30 facts and 1.9 times fewer with 300.
- Graph used more tokens than Text on 10 of the 40 questions, all with short answers to find.
- All 120 sessions came to about $0.18 at list prices.

## Limits

- Four projects and one model, so there are no intervals here. It is a pilot, not proof.
- Every cause was recorded perfectly, with exact ids. Real notes aren't like that.
- `memory.py` stood in for finch, so this says nothing about finch's speed.

## Files

`results.jsonl` has every reply, and `settings.json` the conditions. To score them again:

```sh
python research/causal/report.py research/phase1/results/pilot
```

The projects are the first two of each size from `generate.py` with `--seed 1`.
