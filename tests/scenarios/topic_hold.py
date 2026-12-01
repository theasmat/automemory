#!/usr/bin/env python3
"""Topic ownership (roadmap M5): a live session's decision topic does not flip under it.

Claude Code's MCP server stays connected and records the auth decision; Codex records another one on the same topic and is told
it was kept as a proposal; Claude's next prompt is asked about it. When Claude disconnects the topic is free again.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from harness import Report, Sandbox  # noqa: E402


class LiveMcp:
    """One MCP server kept open, like an agent session's."""

    def __init__(self, sb, agent):
        self.p = subprocess.Popen([sb.bin, "mcp", "--agent", agent], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, cwd=sb.project, env=sb.env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": agent, "version": "1"}})

    def send(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            resp = json.loads(self.p.stdout.readline())
            if resp.get("id") == self.n:
                return resp

    def call(self, tool, **arguments):
        text = self.send("tools/call", {"name": tool, "arguments": arguments})["result"]["content"][0]["text"]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


def main():
    sb = Sandbox("hold")
    rep = Report("topic ownership")
    claude = None
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project.resolve()))
        cwd = str(sb.project)

        def prompt():
            return sb.hook("claude", "prompt", {"session_id": "cc-1", "hook_event_name": "UserPromptSubmit", "prompt": "go on", "cwd": cwd})[1]

        prompt()
        claude = LiveMcp(sb, "claude")
        args = {"topic": "auth", "decision": "Server sessions", "reason": "simple", "project_id": "shop"}
        mine = claude.call("decision.record", **args)
        rep.check(mine.get("status") == "recorded", "Claude records the auth decision", json.dumps(mine)[:200])
        sb.hook("claude", "post-tool", {"session_id": "cc-1", "hook_event_name": "PostToolUse", "cwd": cwd,
                                        "tool_name": "mcp__automemory__decision_record", "tool_input": args, "tool_response": {"status": "recorded"}})

        theirs = sb.mcp("decision.record", topic="auth", decision="Use JWT", reason="stateless", agent="codex", project_id="shop")
        rep.check(theirs.get("status") == "proposed" and "holds" in theirs.get("next_action", ""),
                  "Codex's decision on Claude's live topic is kept as a proposal", json.dumps(theirs)[:300])
        got = sb.mcp("decision.get", topic="auth", project_id="shop")
        rep.check("Server sessions" in json.dumps(got.get("active")), "Claude's decision stays in force", json.dumps(got)[:200])

        told = prompt()
        rep.check("proposes on \\\"auth\\\" (you hold this topic" in told and "Use JWT" in told,
                  "Claude's next prompt is asked about Codex's proposal", told[:400])
        inbox = sb.run("proposal", "list").stdout
        rep.check("Use JWT" in inbox, "the proposal is also in the Inbox", inbox[:300])

        claude.close()
        claude = None
        free = sb.mcp("decision.record", topic="auth", decision="Use JWT", reason="stateless", agent="codex", project_id="shop")
        rep.check(free.get("status") == "recorded", "after Claude disconnects, the topic is free", json.dumps(free)[:200])
    finally:
        if claude:
            claude.close()
        sb.cleanup()
    return rep.finish()


if __name__ == "__main__":
    sys.exit(main())
