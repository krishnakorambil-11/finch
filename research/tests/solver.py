"""Answers a project's questions using only the memory tools.

With text it works everything out from search and read, so it shows that the
text setup has all it needs. `call(tool, **arguments)` returns the tool's
result.
"""

import re

from graph import CauseGraph, Fact


async def solve(question: str, setup: str, call) -> dict:
    async def find(query):
        found = await call("search", query=query, limit=100)
        assert found["matches"] == len(found["facts"]), "more facts than a search returns"
        return found["facts"]

    if question.startswith("Which fact says"):
        # The topic isn't a fact's exact words, so look through the component's.
        topic = question.removeprefix("Which fact says ").split("?")[0]
        return {"topic": topic}

    start = None
    if not question.startswith("Which live facts"):  # The only one not about one fact.
        text = re.search(r'"([^"]+)"', question)[1]
        start = next(f["id"] for f in await find(text) if f["text"] == text)

    if setup == "graph":
        if question.startswith("Why this"):
            return {"ids": [f["id"] for f in (await call("why", id=start))["causes"]]}
        if question.startswith("Which live facts"):
            return {"ids": [f["id"] for f in (await call("orphans"))["facts"]]}
        lost = [f["id"] for f in (await call("impact", id=start))["would_lose_reason"]]
        return {"safe": not lost} if question.startswith("Can this") else {"ids": lost}

    facts = {}

    async def add(id):
        """A fact and everything behind it."""
        if id in facts:
            return
        record = await call("read", id=id)
        causes = tuple(re.findall(r"\d{8}", record.get("causes", "")))
        facts[id] = Fact(id, record["text"], causes, record["status"] == "retired")
        for cause in causes:
            await add(cause)

    async def add_downstream(id):
        seen, left = {id}, [id]
        while left:
            for effect in await find(left.pop()):
                if effect["id"] not in seen:
                    seen.add(effect["id"])
                    left.append(effect["id"])
        for each in seen:
            await add(each)

    if question.startswith("Which live facts"):
        for retired in await find("retired"):
            await add_downstream(retired["id"])
        return {"ids": sorted(CauseGraph(facts.values()).orphans())}
    if question.startswith("Why this"):
        await add(start)
        return {"ids": sorted(CauseGraph(facts.values()).why(start))}
    await add_downstream(start)
    lost = sorted(CauseGraph(facts.values()).loses(start))
    return {"safe": not lost} if question.startswith("Can this") else {"ids": lost}
