"""An Antigravity session's goal (the user's first prompt) reaches the hand-off the next session gets, like Claude Code's and Codex's."""
from _h import Report, machine, run

GOAL = "Add zebra discount codes to the cart in three steps"


def main():
    rep = Report("agy hands off its goal")
    sb = machine("agygoal")
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project))
        cwd = str(sb.project)
        base = {"conversationId": "ag-1", "session_id": "ag-1", "cwd": cwd, "workspacePaths": [cwd]}
        # Antigravity's PreInvocation payload, as agy 1.5 sends it
        sb.hook("agy", "boot", {**base, "hookEventName": "PreInvocation", "invocationNum": 0, "initialNumSteps": 0, "lastUserInput": GOAL})
        (sb.project / "cart.py").write_text("CODES = {}\n")
        call = {"name": "write_to_file", "args": {"TargetFile": str(sb.project / "cart.py")}}
        sb.hook("agy", "pre-tool", {**base, "toolCall": call})
        sb.hook("agy", "post-tool", {**base, "toolCall": call})
        sb.hook("agy", "boot", {**base, "hookEventName": "PreInvocation", "invocationNum": 1, "initialNumSteps": 2, "lastUserInput": "keep going"})
        sb.hook("agy", "stop", {**base, "hookEventName": "Stop", "lastUserInput": "keep going", "fullyIdle": True})
        out = sb.hook("claude", "session-start", {"session_id": "cc-2", "hook_event_name": "SessionStart", "source": "startup", "cwd": cwd})[1]
        out += sb.hook("claude", "prompt", {"session_id": "cc-2", "hook_event_name": "UserPromptSubmit", "prompt": "continue", "cwd": cwd})[1]
        rep.check("zebra discount codes" in out, "the next session is told what the agy session was asked to do", out[:400])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
