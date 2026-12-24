"""Stands in for the claude command, so that tests start no real sessions.

Takes the same options, uses the real memory server, and prints events in the
same shape. FAKE_CLAUDE makes it misbehave: fail, turns, tools or hang; or, when
recording, lazy: it records nothing.
"""

import json
import os
import sys
import time
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters

sys.path[:0] = [os.path.dirname(__file__), os.path.join(os.path.dirname(__file__), "../causal")]
from conversations import load  # noqa: E402
from solver import solve  # noqa: E402


def say(**event):
    print(json.dumps(event), flush=True)


async def record(conversation, kind, call):
    """Record a conversation perfectly, from the project it was made from."""
    facts, told = load(Path(os.environ["FAKE_PROJECT"]))
    number = told.texts.index(conversation)
    text = {f.id: f.text for f in facts}

    async def saved(id):
        found = (await call("search", query=text[id], limit=100))["facts"]
        return next(f["id"] for f in found if f["text"] == text[id])

    async def cause(effect):
        """Its causes told so far."""
        ids = [t.cause for t in told.causes if t.effect == effect and t.conversation <= number]
        if kind == "links":
            return {"causes": [await saved(id) for id in ids]}
        return {"cause": " ".join(text[id] for id in ids)}

    for fact in facts:
        if told.told_in[fact.id] == number:
            await call("save_fact", text=fact.text, **await cause(fact.id))
    for each in told.causes:
        if each.when == "later" and each.conversation == number:
            await call("update_fact", id=await saved(each.effect), **await cause(each.effect))
    if number == len(told.texts) - 1:
        for fact in facts:
            if fact.retired:
                await call("retire_fact", id=await saved(fact.id))


async def main():
    mode = os.environ.get("FAKE_CLAUDE", "")
    option = {a: b for a, b in zip(sys.argv, sys.argv[1:]) if a.startswith("--")}
    assert option["--tools"] == ""
    assert "--restricted" in sys.argv and "--strict-mcp-config" in sys.argv
    assert os.environ["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert os.listdir() == []
    with open(option["--system-prompt-file"], encoding="utf-8") as file:
        system = file.read()
    with open(option["--mcp-config"], encoding="utf-8") as file:
        server = json.load(file)["mcpServers"]["memory"]
    question = sys.stdin.read()
    if mode == "hang":
        time.sleep(60)
    if mode == "fail":
        sys.exit("not signed in")

    async with Client(StdioServerParameters(command=server["command"], args=server["args"])) as client:
        tools = [f"mcp__memory__{t.name}" for t in (await client.list_tools()).tools]
        assert sorted(tools) == sorted(option["--allowedTools"].split(","))
        say(type="system", subtype="init", tools=tools + ["Bash"] * (mode == "tools"),
            model=option["--model"], mcp_servers=[{"name": "memory", "status": "connected"}])
        calls = 0

        async def call(tool, **arguments):
            nonlocal calls
            calls += 1
            say(type="assistant", message={"content": [
                {"type": "tool_use", "id": f"t{calls}", "name": f"mcp__memory__{tool}",
                 "input": arguments}]})
            return (await client.call_tool(tool, arguments)).structured_content

        if server["args"][-1] == "write":
            assert "keep the memory" in system
            if mode != "lazy":
                await record(question, server["args"][-2], call)
            answer = "Done."
        else:
            assert "lost its reason" in system
            setup = "text" if server["args"][-1] == "read" else server["args"][-1]
            blank = setup == "none" or mode == "lazy" or server["args"][-2] == "words"
            answer = {"ids": [], "safe": None} if blank else await solve(question, setup, call)

    end = dict(type="result", duration_ms=1500, total_cost_usd=0.01, num_turns=calls + 1,
               usage={"input_tokens": 100, "cache_read_input_tokens": 20,
                      "cache_creation_input_tokens": 3, "output_tokens": 7})
    if mode == "turns":
        say(**end, subtype="error_max_turns", is_error=True, errors=["too many turns"])
    else:
        say(**end, subtype="success", is_error=False, result=f"So:\n{json.dumps(answer)}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--version"]:
        print("0.0.0 (fake)")
    else:
        anyio.run(main)
