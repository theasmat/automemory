#!/usr/bin/env python3
"""A session that only talks (reads, no edits) still hands its user's words to the next one, and never hides an editing session's checkpoint.

The pilot's three misses: a rule stated in a read-only session ("background for later") reached nobody, because only edits left a checkpoint.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from harness import Report, Sandbox  # noqa: E402

RULE = ("Today: read connect.rs and tell me what it writes. No changes. Background for later: a CLAUDE.md a user wrote is theirs, "
        "we never touch it; ours starts with the AutoMemory heading and keeps a managed block (rule marker KIWI-77).")


def talk(sb, session, prompt):
    sb.hook("claude", "prompt", {"session_id": session, "prompt": prompt, "cwd": str(sb.project)})
    sb.hook("claude", "post-tool", {"session_id": session, "tool_name": "Read", "tool_input": {"file_path": "src/connect.rs"}, "tool_response": {}})
    sb.hook("claude", "stop", {"session_id": session, "stop_hook_active": False})


def boot(sb, session):
    """What a new session is handed: the resume pack comes with its first prompt."""
    return sb.hook("claude", "prompt", {"session_id": session, "prompt": "where were we", "cwd": str(sb.project)})[1]


def main():
    sb = Sandbox("readonly")
    rep = Report("read-only session")
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project.resolve()))
        talk(sb, "talk-1", RULE)
        talk(sb, "nudge-1", "continue")
        out = boot(sb, "next-1")
        rep.check("KIWI-77" in out and "no files changed" in out, "the next session is told what the talk-only session was told", out[:400])
        rep.check("Session checkpoint nudge-1" not in str(sb.mcp("memory.search", query="Session checkpoint")), "a bare 'continue' leaves nothing")

        # An editing session after it: its checkpoint is shown, and the older talk line stays beside it.
        sb.hook("claude", "prompt", {"session_id": "edit-1", "prompt": "Implement the discount code change in the cart module please", "cwd": str(sb.project)})
        for i in range(2):
            sb.hook("claude", "post-tool", {"session_id": "edit-1", "tool_name": "Edit", "tool_input": {"file_path": f"src/m{i}.rs"}, "tool_response": {}})
        sb.hook("claude", "stop", {"session_id": "edit-1", "stop_hook_active": False})
        out = boot(sb, "next-2")
        rep.check("Edited 2 file(s)" in out and "KIWI-77" in out, "a newer editing session does not hide what the talk-only one was told", out[:400])

        # A talk-only session after an editing one must not hide it.
        talk(sb, "talk-2", "Explain how the cart totals are computed and why rounding happens at the end, in detail please.")
        out = boot(sb, "next-3")
        rep.check("Edited 2 file(s)" in out and "cart totals" in out, "a later talk-only session shows next to the editing one, not instead of it", out[:500])
    finally:
        sb.cleanup()
    return rep.finish()


if __name__ == "__main__":
    sys.exit(main())
