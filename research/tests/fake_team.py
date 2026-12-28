"""Stands in for the claude command in the test of shared memory. It searches
for each longer word of the error, tries the fixes it finds, then the other
changes in order, those that failed before last, and saves what happened."""

import json
import re
import sys

import anyio
from mcp import Client, StdioServerParameters


def say(**event):
    print(json.dumps(event), flush=True)


async def main():
    option = {a: b for a, b in zip(sys.argv, sys.argv[1:]) if a.startswith("--")}
    with open(option["--mcp-config"], encoding="utf-8") as file:
        server = json.load(file)["mcpServers"]["memory"]
    with open(option["--system-prompt-file"], encoding="utf-8") as file:
        system = file.read()
    prompt = sys.stdin.read()
    options = re.findall(r"^- (.*)$", prompt, re.MULTILINE)
    error = prompt.split("The log says:\n\n")[1].split("\n")[0]
    async with Client(StdioServerParameters(command=server["command"], args=server["args"])) as client:
        tools = [f"mcp__memory__{t.name}" for t in (await client.list_tools()).tools]
        assert sorted(tools) == sorted(option["--allowedTools"].split(","))
        say(type="system", subtype="init", tools=tools, model=option["--model"],
            mcp_servers=[{"name": "memory", "status": "connected"}])
        requests = 0

        async def call(tool, **arguments):
            nonlocal requests
            requests += 1
            say(type="assistant", message={"id": f"m{requests}", "usage": {"input_tokens": 100 * requests}, "content": [
                {"type": "tool_use", "id": f"t{requests}", "name": f"mcp__memory__{tool}", "input": arguments}]})
            result = await client.call_tool(tool, arguments)
            assert not result.is_error, result.content[0].text
            content = result.structured_content
            return content["result"] if list(content) == ["result"] else content

        past = []
        if "This is the one that matches" in system:
            past = [json.loads(re.search(r"matches: (\{.*?\})\. ", system)[1])]
            past[0]["attempts"] = json.loads(past[0].get("attempts", "[]"))
        elif len(tools) > 1 and "don't search again" not in system:
            for word in re.findall(r"[A-Za-z]{5,}", error):
                past += [await call("read_debug", id=r["id"]) for r in await call("search_debug", query=word)]
        first = [r["fix"] for r in past if r.get("fix") in options]
        failed = {a for r in past for a in r.get("attempts", []) if a in options}
        tried, fix = [], ""
        for change in list(dict.fromkeys(first + sorted(options, key=lambda o: (o in failed, o))))[:5]:
            told = await call("try_change", change=change)
            if "The bug is gone" in told:
                fix = change
                break
            tried.append(change)
        if len(tools) > 1:
            await call("save_debug", error=error, status="fixed" if fix else "open", fix=fix, attempts=tried)
    say(type="result", subtype="success", is_error=False, result="Done.", duration_ms=1500,
        total_cost_usd=0.01, usage={"input_tokens": 300, "output_tokens": 7})


if __name__ == "__main__":
    if sys.argv[1:] == ["--version"]:
        print("0.0.0 (fake)")
    else:
        anyio.run(main)
