#!/usr/bin/env python3
"""Since-your-last-prompt digest (roadmap M3 and M4): what another agent decided reaches a running session on its next prompt.

Claude Code is mid-session; Codex records a decision; Claude's next prompt is told, once. Antigravity hears it on its next step.
Another session's edit to a file this one read is told too. A quiet project says nothing, and the prompt hook stays fast.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from harness import Report, Sandbox, percentile  # noqa: E402


def main():
    sb = Sandbox("since")
    rep = Report("since your last prompt")
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project.resolve()))
        cwd = str(sb.project)

        def prompt(session):
            return sb.hook("claude", "prompt", {"session_id": session, "hook_event_name": "UserPromptSubmit", "prompt": "go on", "cwd": cwd})[1]

        def agy_step(n):
            return sb.hook("agy", "boot", {"conversationId": "ag-1", "session_id": "ag-1", "invocationNum": n, "cwd": cwd})[1]

        prompt("cc-1")  # first prompt: the resume pack, and the mark is set
        agy_step(0)
        quiet = prompt("cc-1")
        rep.check("Since your last prompt" not in quiet, "a quiet project adds nothing", quiet[:200])

        sb.mcp("decision.record", topic="auth", decision="Use JWT with 15 minute expiry", reason="stateless API",
               agent="codex", project_id="shop")
        told = prompt("cc-1")
        rep.check("Since your last prompt" in told and "Use JWT" in told and "auth" in told,
                  "Codex's decision reaches Claude's next prompt", told[:400])
        again = prompt("cc-1")
        rep.check("Use JWT" not in again, "it is told once", again[:200])

        step = agy_step(1)
        rep.check("Use JWT" in step and "injectSteps" in step, "Antigravity hears it on its next step", step[:400])

        # M4: Claude reads the auth decision, Codex changes it, Claude's next prompt leads with that.
        sb.hook("claude", "post-tool", {"session_id": "cc-1", "hook_event_name": "PostToolUse", "cwd": cwd,
                                        "tool_name": "mcp__automemory__decision_get", "tool_input": {"topic": "auth"},
                                        "tool_response": {"active": "Use JWT with 15 minute expiry"}})
        prompt("cc-1")
        sb.mcp("decision.record", topic="queue", decision="Use SQS", reason="managed", agent="codex", project_id="shop")
        sb.mcp("decision.record", topic="auth", decision="Use opaque tokens", reason="revocation", agent="codex", project_id="shop")
        told = prompt("cc-1")
        lead = told.find("a decision you read changed")
        rep.check(lead != -1 and "Use opaque tokens" in told and "replacing" in told and lead < told.find("Use SQS"),
                  "a decision Claude read and Codex changed is named first", told[:500])

        # Gemini CLI: its BeforeAgent hook gets the digest in its own schema.
        sb.hook("gemini", "prompt", {"session_id": "gm-1", "hook_event_name": "BeforeAgent", "prompt": "hi", "cwd": cwd})
        sb.mcp("decision.record", topic="cache", decision="Use Redis", reason="shared", agent="codex", project_id="shop")
        g = sb.hook("gemini", "prompt", {"session_id": "gm-1", "hook_event_name": "BeforeAgent", "prompt": "go on", "cwd": cwd})[0] or {}
        rep.check(g.get("hookSpecificOutput", {}).get("hookEventName") == "BeforeAgent" and "Use Redis" in json.dumps(g),
                  "Gemini CLI's BeforeAgent hook gets it in its own schema", json.dumps(g)[:300])

        # Agents that record nothing still leave edits: another Claude session edits a file this one read.
        f = str(sb.project / "shop" / "users.py")
        sb.hook("claude", "post-tool", {"session_id": "cc-1", "hook_event_name": "PostToolUse", "cwd": cwd, "tool_name": "Read",
                                        "tool_input": {"file_path": f}, "tool_response": {}})
        prompt("cc-1")
        sb.hook("claude", "post-tool", {"session_id": "cc-2", "hook_event_name": "PostToolUse", "cwd": cwd, "tool_name": "Edit",
                                        "tool_input": {"file_path": f, "old_string": "get_user", "new_string": "find_user"},
                                        "tool_response": {}})
        told = prompt("cc-1")
        rep.check("in another session edited" in told and "users.py (you read it)" in told,
                  "another session's edit to a file Claude read is told", told[:400])

        times = []
        for _ in range(15):
            t = time.perf_counter()
            prompt("cc-1")
            times.append((time.perf_counter() - t) * 1000)
        p95 = percentile(times, 95)
        rep.check(p95 < 150, f"prompt hook p95 {p95:.1f} ms with the digest", json.dumps([round(x, 1) for x in times]))
    finally:
        sb.cleanup()
    return rep.finish()


if __name__ == "__main__":
    sys.exit(main())
