"""Antigravity CLI is shown AutoMemory tools under names it accepts (^[a-zA-Z0-9_-]{1,64}$), and calling them works."""
import json
import re
import subprocess

from _h import Report, machine, run

VALID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def rpc(sb, agent, *calls):
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": agent, "version": "1"}}}]
    msgs += [{"jsonrpc": "2.0", "id": i + 2, "method": m, "params": p} for i, (m, p) in enumerate(calls)]
    r = subprocess.run([sb.bin, "mcp", "--agent", agent], input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, cwd=sb.project, env=sb.env, timeout=60)
    out = {}
    for line in r.stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        out[d.get("id")] = d
    return out


def main():
    rep = Report("tool names Antigravity accepts")
    sb = machine("agytools")
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project))
        names = [t["name"] for t in rpc(sb, "agy", ("tools/list", {}))[2]["result"]["tools"]]
        bad = [n for n in names if not VALID.match(n)]
        rep.check(names and not bad, "every tool name agy is shown passes its name check", str(bad[:5]))
        rep.check(len(set(names)) == len(names), "no two tools share a name")
        rec = [n for n in names if "decision" in n and "record" in n]
        rep.check(len(rec) == 1, "the decision-record tool is among them", str(names[:8]))
        if rec:
            res = rpc(sb, "agy", ("tools/call", {"name": rec[0], "arguments": {"topic": "money", "decision": "Integer cents everywhere", "reason": "floats lose cents", "project_id": "shop"}}))[2]
            rep.check(not res.get("error") and not res.get("result", {}).get("isError"), "calling it under that name works", json.dumps(res)[:200])
        got = json.dumps(sb.mcp("decision.get", topic="money", project_id="shop"))
        rep.check("Integer cents" in got, "and the decision is recorded for every agent", got[:200])
        claude = [t["name"] for t in rpc(sb, "claude", ("tools/list", {}))[2]["result"]["tools"]]
        rep.check("decision.record" in claude, "other agents keep the documented names")
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
