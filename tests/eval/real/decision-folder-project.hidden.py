"""A decision an agent records without naming a project belongs to the project of the folder its server runs in."""
from _h import Report, machine, run


def main():
    rep = Report("decisions attach to the folder's project")
    s = machine("rules")
    try:
        p = s.project
        (p / "AGENTS.md").write_text("# Team rules\n\nUse tabs.\n")
        s.mcp("project.register", slug="shop", display_name="shop", path=str(p))
        s.mcp("decision.record", topic="payments", decision="Use Stripe webhooks", reason="polling missed events", project_id="shop", agent="claude")
        rep.check(s.run("export-rules").returncode == 0, "export-rules runs")
        rep.check(s.run("export-rules", "--check").returncode == 0, "--check passes when current")
        s.mcp("decision.record", topic="auth", decision="JWT in httpOnly cookie", reason="XSS", agent="claude")
        rep.check(s.run("export-rules", "--check").returncode != 0, "a decision recorded with no project makes the project's files out of date")
        s.hook("claude", "prompt", {"session_id": "r1", "prompt": "hello", "cwd": str(p)})
        rep.check("httpOnly cookie" in (p / "AGENTS.md").read_text(), "and reaches the project's AGENTS.md")
    finally:
        s.cleanup()
    return rep.finish()


run(main)
