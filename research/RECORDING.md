# Step 6: can Claude record causes correctly?

**Status, 2026-12-24:** run on made-up conversations; [the results](results/README.md). The check on real conversations hasn't been done, as it needs the user's labels.

```sh
# Make the projects, and read one's conversations
python research/causal/generate.py --projects 4 --size 30 --seed 3 --out research/data/recording-3
python research/causal/conversations.py research/data/recording-3/s3-n30-001.json
# Say what would run. Add --yes to start it, which uses Claude usage
python research/causal/record.py --projects research/data/recording-3 --out research/data/recorded-3
# Score it
python research/causal/report_recording.py research/data/recording-3 research/data/recorded-3
```

The [pilot](results/pilot/README.md) gave Claude perfect records. In real use, Claude makes the records itself, from conversations where causes are mentioned in passing. If it gets them wrong, every answer built on them is wrong too, with or without a graph.

**Questions:**
1. How many causes does Claude record correctly, and which kinds does it miss?
2. How much worse are the answers than with perfect records?
3. Is it better to record a cause as a link to another fact, or in words, as finch's `cause` field does today?

## What to expect

[Memories That Outlive Their Reasons](https://arxiv.org/abs/2610.25123) measured something close. Its recording agent found every link told in the same session, 84% of those told in an earlier one, and 66% of those told later. It never made one up. So the likely failure is a **missing** cause, mostly when cause and effect come up in different conversations. This test is built to show that, and to see whether it holds for software decisions.

## Conversations

Made from `generate.py` projects with a new seed, so the true causes are known. Each project of 30 facts becomes 6 short conversations between a developer and Claude, written from templates by code. Each cause is told in one of these ways, and labelled with it:

| Way | Example |
|---|---|
| Outright | "We're moving the tag editor to C **because** the Perth customer blocks unknown addresses." |
| Loosely | "You remember the Perth customer? **So** the tag editor is written in plain C." |
| By reference | "Same reason as the tag editor: the export goes to XML." |
| In an earlier conversation | The cause was discussed two conversations ago, and is only named now |
| Later | "By the way, the reason we did XML back then was the Perth thing." |

And these, which must **not** be recorded as causes:

| Trap | Example |
|---|---|
| Mentioned together | Two facts in one conversation with nothing linking them |
| Rejected reason | "It's not because of the Perth customer, that was sorted out." |
| No reason given | "We just went with XML." |

Some facts are also retired in a later conversation, which Claude should record.

**Then a real check:** a few of the real conversations finch was built in, with causes labelled by hand by the user. Those can hold private things, so the user picks them, and neither they nor their labels are committed. Template conversations are tidier than real ones, so this is the result to trust most.

## What is compared

Claude reads the conversations in order, each in a new session, with one memory for the project. It gets `search`, `read`, `save_fact`, `update_fact` and `retire_fact`.

| Setup | A cause is recorded as |
|---|---|
| Links | Ids of other facts |
| Words | A sentence, as in finch's `cause` field today |
| Perfect | Links written by the generator: the best that could be done |

A new session is then asked the 10 questions about each project's finished memory, with `search` and `read` only. The graph tools are left out: the pilot answered that, and they can't work on Words.

## Scoring

- **Matching:** each recorded fact is matched by code to the true fact it shares most words with. Facts below a set overlap count as invented, and close calls are listed to be checked by hand.
- **Causes, in Links:** how many true causes were recorded (recall), and how many recorded causes are true (precision), for each way of telling them. Traps count against precision.
- **Causes, in Words:** which facts a sentence means can't be scored reliably by code. So Words is judged on its answers only.
- **Answers:** ids are turned back into true facts, then scored as in the pilot. This is the only score all three setups share.

Decided before running:

| Result | What it means for finch |
|---|---|
| Links finds at least 80% of causes, at least 90% of what it records is right, and its answers are within 10 points of Perfect | Recording works. Add linked causes to finch's records |
| Words answers within 5 points of Links | Links aren't worth it. Keep the `cause` field as it is |
| Links finds under 80%, mostly missing causes told in another conversation | Try asking Claude to search for the cause before saving, then test again |
| Under 90% of what it records is right | Wrong causes are worse than none. Don't add links |

These limits are judgement calls, made now so they can't be chosen to suit the result.

## Order of work

| # | Step | Check |
|---|---|---|
| 1 | Conversation writer | Every true cause is told exactly once, and each way of telling it appears in every project |
| 2 | Memory that can be written to, and the matching | A fake Claude that records perfectly scores 1, and one that records nothing scores 0 |
| 3 | One project, by hand | Read the conversations and records: would a person get these right? |
| 4 | Pilot: 4 projects | About 48 recording sessions and 120 question sessions |
| 5 | Real conversations | Labelled by the user before Claude's records are seen |

Step 3 is there because the first pilot turned out too easy, which only showed after running it. If one project is already perfect, make the conversations harder before the other three.

## Practice project

Project 1 of seed 2 was used to check the test, so it isn't part of the result. The first try found 11 of 36 causes, partly because the conversations were unfair:
- "With X, I think Y" was saved as a belief of the developer's, which is a fair reading.
- "I never said why" was used where a reason had been given, so Claude took the first one back.
- "I keep coming back to X. OK: Y" was too vague.

With those reworded it found 24 of 36. Claude's instructions weren't changed. The mistakes left were ones a careful reader wouldn't make, so the real run uses new projects, from seed 3, with nothing changed after seeing them.

## Limits

- One thing this doesn't test is whether Claude **remembers to record** at all while busy with other work. Here it is told to.
