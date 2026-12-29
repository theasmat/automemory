#!/usr/bin/env python3
"""A Claude Code session end to end through the hooks: edits, a commit, then stop.

Checks that Stop leaves a progress checkpoint for sessions that
edited files (and none for read-only ones).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from harness import Report, Sandbox  # noqa: E402


def tool(sb, session, name, **tool_input):
    sb.hook("claude", "post-tool", {"session_id": session, "tool_name": name, "tool_input": tool_input,
                                    "tool_response": {}})


def main():
    sb = Sandbox("lifecycle")
    rep = Report("session lifecycle")
    try:
        for i in range(3):
            tool(sb, "edit-session", "Edit", file_path=f"src/mod{i}.rs")
        tool(sb, "edit-session", "Bash", command="cargo test")
        sb.hook("claude", "stop", {"session_id": "edit-session", "stop_hook_active": False})
        # Stop fires after every agent turn: more edits, another Stop.
        for i in range(3, 6):
            tool(sb, "edit-session", "Edit", file_path=f"src/mod{i}.rs")
        sb.hook("claude", "stop", {"session_id": "edit-session", "stop_hook_active": False})

        tool(sb, "read-session", "Read", file_path="README.md")
        sb.hook("claude", "stop", {"session_id": "read-session", "stop_hook_active": False})

        found = sb.mcp("memory.search", query="Session checkpoint")
        text = str(found)
        rep.check("Session checkpoint" in text, "editing session leaves a checkpoint memory", text[:200])
        rep.check("Edited 6 file(s)" in text and "src/mod0.rs" in text, "checkpoint states which files were edited", text[:200])
        rep.check(text.count("Session checkpoint edit-ses") == 1,
                  "two Stops of one session leave exactly one checkpoint", text[:300])
        rep.check("Session checkpoint read-ses" not in text, "read-only session leaves no checkpoint", text[:200])

        # ...but what the user told it still reaches the next session (a read-only session writes no hand-off; the pilot of the real-task
        # eval lost a rule given that way)
        sb.mcp("project.register", slug="app", display_name="app", path=str(sb.project))
        cwd = str(sb.project)
        sb.hook("claude", "prompt", {"session_id": "talk-session", "hook_event_name": "UserPromptSubmit", "cwd": cwd,
                                     "prompt": "Read-only today. For later: Gemini CLI reads hook timeouts in milliseconds."})
        sb.hook("claude", "stop", {"session_id": "talk-session", "stop_hook_active": False, "cwd": cwd})
        out = sb.hook("claude", "prompt", {"session_id": "next-session", "hook_event_name": "UserPromptSubmit", "prompt": "fix the hooks", "cwd": cwd})[1]
        rep.check("Gemini CLI reads hook timeouts in milliseconds" in out, "what the user told a read-only session reaches the next one", out[:300])
    finally:
        sb.cleanup()
    return rep.finish()


if __name__ == "__main__":
    sys.exit(main())
