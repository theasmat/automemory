"""A session holding owed work is reminded once at Stop, then allowed to stop (no reminder loop)."""
from _h import Report, machine, run


def main():
    rep = Report("Stop reminds once")
    sb = machine("stoponce")
    try:
        sb.mcp("project.register", slug="app", display_name="app", path=str(sb.project))
        sb.mcp("task.create", session_id="lead", title="Add the token table", project_id="app")
        t = sb.mcp("task.next", session_id="agent-c", project_id="app")
        rep.check("token table" in str(t), "the session claims the task", str(t)[:200])
        cwd = str(sb.project)
        stop = lambda: sb.hook("claude", "stop", {"session_id": "agent-c", "hook_event_name": "Stop", "stop_hook_active": False, "cwd": cwd})[1]  # noqa: E731
        first, second, third = stop(), stop(), stop()
        rep.check('"block"' in first and "token table" in first, "the first Stop is reminded of the claimed task", first[:200])
        rep.check('"block"' not in second and '"block"' not in third, "later Stops are let through", (second + third)[:200])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
