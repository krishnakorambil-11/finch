"""Stands in for the claude command in the test of how much detail is worth
saving. It saves perfectly, and answers from the memory's fields alone.
FAKE_CLAUDE makes it fail, or save nothing (lazy)."""

import json
import os
import re
import sys

import anyio
from mcp import Client, StdioServerParameters

sys.path[:0] = [os.path.join(os.path.dirname(__file__), "../causal")]
from bugs import CONSTRAINTS, DEALT  # noqa: E402
from detail import true_record  # noqa: E402
from stories import conversation  # noqa: E402


def say(**event):
    print(json.dumps(event), flush=True)


def choose(task, record):
    """The answer that the record's fields settle, or E."""
    options = dict(re.findall(r"^([A-D])\) (.*)$", task, re.MULTILINE))
    if "conversation" in record:
        bug = next(b for b in DEALT if conversation(b) == record["conversation"])
        record = true_record(bug, 4)
    if "What fixed it?" in task:
        fits = [k for k, v in options.items() if v == record["fix"]]
    elif "What should we look for?" in task:
        fits = [k for k, v in options.items() if v == record.get("cause")]
    elif "try last time?" in task:
        tried = record.get("attempts", "")
        fits = [k for k, v in options.items() if tried and not v in tried]
    else:
        lifted = [lifted for reason, lifted in CONSTRAINTS if reason in record.get("notes", "")]
        fits = [k for k, v in options.items() if v in lifted]
    return fits[0] if len(fits) == 1 else "E"


async def main():
    mode = os.environ.get("FAKE_CLAUDE", "")
    option = {a: b for a, b in zip(sys.argv, sys.argv[1:]) if a.startswith("--")}
    with open(option["--mcp-config"], encoding="utf-8") as file:
        server = json.load(file)["mcpServers"]["memory"]
    prompt = sys.stdin.read()
    if mode == "fail":
        sys.exit("not signed in")
    async with Client(StdioServerParameters(command=server["command"], args=server["args"])) as client:
        tools = [f"mcp__memory__{t.name}" for t in (await client.list_tools()).tools]
        assert sorted(tools) == sorted(filter(None, option["--allowedTools"].split(",")))
        say(type="system", subtype="init", tools=tools, model=option["--model"],
            mcp_servers=[{"name": "memory", "status": "connected"}])
        requests = 0

        def request(*content):
            nonlocal requests
            requests += 1
            say(type="assistant", message={"id": f"m{requests}", "content": list(content), "usage": {
                "input_tokens": 100 * requests, "output_tokens": 1}})

        async def call(tool, **arguments):
            request({"type": "tool_use", "id": f"t{requests}", "name": f"mcp__memory__{tool}", "input": arguments})
            return (await client.call_tool(tool, arguments)).structured_content

        level, writing = int(server["args"][-2]), server["args"][-1] == "write"
        if writing:
            if mode != "lazy":
                bug = next(b for b in DEALT if conversation(b) == prompt)
                await call("save_debug", **true_record(bug, level))
            answer = "Done."
        else:
            answer = "E"
            bug = next(b for b in DEALT if f"the {b.part} " in prompt)
            found = await call("search_debug", query=bug.error) if level else {"records": []}
            if found["records"]:
                answer = choose(prompt, await call("read_debug", id=found["records"][0]["id"]))
            answer = f"So.\n\n**Answer: {answer}**"
        request({"type": "text", "text": answer})
    say(type="result", subtype="success", is_error=False, result=answer, duration_ms=1500,
        total_cost_usd=0.01, usage={"input_tokens": 300, "output_tokens": 7})


if __name__ == "__main__":
    if sys.argv[1:] == ["--version"]:
        print("0.0.0 (fake)")
    else:
        anyio.run(main)
