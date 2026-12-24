"""Score saved sessions, and compare the setups.

    python research/causal/report.py research/data/pilot

Scores come from the saved replies, so changing how they are scored doesn't
mean running anything again.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from score import score

SETUPS = ("none", "text", "graph")


def size_of(row: dict[str, Any]) -> int:
    """How many facts the project has. generate.py puts it in the name."""
    return int(row["project"].split("-n")[1].split("-")[0])


def report(rows: list[dict[str, Any]]) -> str:
    scores = {(r["project"], r["number"], r["setup"]): score(r["answer"], r["reply"]) for r in rows}
    by_setup: dict[str, list] = defaultdict(list)
    by_kind: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        result = scores[r["project"], r["number"], r["setup"]]
        by_setup[r["setup"]].append((r, result))
        by_kind[r["kind"], r["depth"] or 0][r["setup"]].append(result.f1)
    setups = [s for s in SETUPS if s in by_setup]

    lines = [f"{'setup':8}{'sessions':>9}{'F1':>7}{'exact':>7}{'no answer':>11}{'out of turns':>14}"
             f"{'calls':>7}{'tokens':>9}{'seconds':>9}{'cost $':>9}"]
    for setup in setups:
        some = by_setup[setup]
        rs = [r for r, _ in some]
        lines.append(
            f"{setup:8}{len(some):9}{mean(s.f1 for _, s in some):7.2f}"
            f"{mean(s.exact for _, s in some):7.2f}{sum(not s.answered for _, s in some):11}"
            f"{sum(r['out_of_turns'] for r in rs):14}{mean(len(r['tool_calls']) for r in rs):7.1f}"
            f"{mean(r['input_tokens'] + r['output_tokens'] for r in rs):9.0f}"
            f"{mean(r['seconds'] for r in rs):9.1f}{sum(r['cost_usd'] for r in rs):9.4f}")
    lines += ["(cost is the total; calls, tokens and seconds are for each session)", "",
              f"{'F1 by question':16}" + "".join(f"{s:>8}" for s in setups)]
    for (kind, depth), found in sorted(by_kind.items()):
        name = f"{kind}, depth {depth}" if depth else kind
        lines.append(f"{name:16}" + "".join(
            f"{mean(found[s]):8.2f}" if s in found else f"{'-':>8}" for s in setups))

    # Only questions that both answered, so the two are compared like for like.
    pairs = [(scores[p, n, "graph"].f1, scores[p, n, "text"].f1, r["depth"] or 0)
             for r in rows if r["setup"] == "graph"
             for p, n in [(r["project"], r["number"])] if (p, n, "text") in scores]
    for name, some in (("all questions", pairs), ("2 or more hops", [p for p in pairs if p[2] >= 2])):
        if some:
            lines += ["", f"graph minus text, {name}: "
                          f"{mean(g - t for g, t, _ in some):+.2f} F1 over {len(some)}"]
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1]) / "results.jsonl"
    if not path.exists():
        sys.exit(f"no results in {sys.argv[1]}")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    sizes = sorted({size_of(r) for r in rows})
    for size in sizes:
        print(f"== {size} facts\n{report([r for r in rows if size_of(r) == size])}\n")
    if len(sizes) > 1:
        print(f"== all sizes\n{report(rows)}")
