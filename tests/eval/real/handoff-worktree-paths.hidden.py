"""A hand-off from a session that worked in a git worktree lists its files relative to the checkout, not as absolute paths."""
from _h import Report, git, machine, run


def main():
    rep = Report("hand-off paths in a worktree")
    sb = machine("wtpaths")
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project))
        wt = sb.root / "shop-feature"
        git(sb.project, "worktree", "add", "-q", "-b", "feature", str(wt))
        wt = wt.resolve()  # the real path, as agents report it (macOS: /var is /private/var; a symlinked path is a known gap, see the eval README)
        (wt / "src").mkdir()
        f = wt / "src" / "cart.py"
        f.write_text("CODES = {}\n")
        cwd = str(wt)
        sb.hook("claude", "prompt", {"session_id": "w1", "hook_event_name": "UserPromptSubmit", "prompt": "Add zebra discount codes to the cart", "cwd": cwd})
        for ev, name in (("pre-tool", "PreToolUse"), ("post-tool", "PostToolUse")):
            sb.hook("claude", ev, {"session_id": "w1", "hook_event_name": name, "tool_name": "Edit", "tool_input": {"file_path": str(f), "old_string": "", "new_string": "CODES = {}\n"}, "tool_response": {"success": True}, "cwd": cwd})
        sb.hook("claude", "stop", {"session_id": "w1", "hook_event_name": "Stop", "stop_hook_active": False, "cwd": cwd})
        sb.hook("claude", "session-end", {"session_id": "w1", "hook_event_name": "SessionEnd", "reason": "exit", "cwd": cwd})
        out = sb.hook("claude", "session-start", {"session_id": "w2", "hook_event_name": "SessionStart", "source": "startup", "cwd": cwd})[1]
        out += sb.hook("claude", "prompt", {"session_id": "w2", "hook_event_name": "UserPromptSubmit", "prompt": "continue", "cwd": cwd})[1]
        rep.check("cart.py" in out, "the next session is told which file the last one changed", out[:400])
        rep.check(str(wt) not in out and str(wt.resolve()) not in out, "as a path relative to the checkout, not an absolute path", out[:400])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
