"""Stands in for the claude command in the test of team size. It searches for
each longer word of the error, turns on the options it finds, then the others
in the manual's order, until the tests pass, and saves which one worked."""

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
    error = sys.stdin.read().split("The log says:\n\n")[1].split("\n")[0]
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
            answer = content["result"] if list(content) == ["result"] else content
            say(type="user", message={"content": [
                {"type": "tool_result", "tool_use_id": f"t{requests}", "content": json.dumps(answer)}]})
            return answer

        past = []
        if len(tools) > 4:
            for word in re.findall(r"[A-Za-z]{5,}", error):
                past += [r["fix"] for r in [await call("read_debug", id=r["id"])
                                            for r in await call("search_debug", query=word)]]
        code, _, manual = await call("list_files")
        text = await call("read_file", path=code)
        line = next(x for x in text.splitlines() if x.strip().startswith("kit."))
        options = re.findall(r"^- `(\w+)`: .*\.$", (await call("read_file", path=manual)).split("## Options")[1], re.M)
        now = line
        for choice in dict.fromkeys([p for p in past if p in options] + options):
            new = line[:-1] + f", {choice}=True)"
            await call("edit_file", path=code, old=now, new=new)
            now = new
            if "5 passed" in await call("run_tests"):
                break
        if len(tools) > 4:
            await call("save_debug", error=error, status="fixed", fix=choice)
    say(type="result", subtype="success", is_error=False, result="Done.", duration_ms=1500,
        total_cost_usd=0.01, usage={"input_tokens": 300, "output_tokens": 7})


if __name__ == "__main__":
    if sys.argv[1:] == ["--version"]:
        print("0.0.0 (fake)")
    else:
        anyio.run(main)
