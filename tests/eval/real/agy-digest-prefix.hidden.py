"""What Antigravity is told at a step names AutoMemory once, not "[AutoMemory] [AutoMemory] ..."."""
import json

from _h import Report, machine, run


def main():
    rep = Report("agy message prefix")
    sb = machine("agyprefix")
    try:
        sb.mcp("project.register", slug="shop", display_name="shop", path=str(sb.project))
        cwd = str(sb.project)
        step = lambda n: sb.hook("agy", "boot", {"conversationId": "ag-1", "session_id": "ag-1", "invocationNum": n, "cwd": cwd})[1]  # noqa: E731
        step(0)
        sb.mcp("decision.record", topic="payments", decision="Stripe webhooks, not polling", reason="polling missed events", project_id="shop", agent="codex", session_id="cx-1")
        raw = step(1)
        rep.check("Stripe webhooks" in raw, "the next agy step hears about the other session's decision", raw[:300])
        msgs = []
        try:
            msgs = [s.get("ephemeralMessage", "") for s in json.loads(raw).get("injectSteps", [])]
        except ValueError:
            pass
        rep.check(msgs and all(m.count("[AutoMemory]") == 1 for m in msgs), "each message names AutoMemory once", str(msgs)[:300])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
