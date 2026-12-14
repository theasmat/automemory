"""export-rules rewrites instruction files without changing their permissions."""
import os
import stat

from _h import Report, machine, run


def main():
    rep = Report("export keeps file permissions")
    s = machine("perms")
    try:
        p = s.project
        (p / "AGENTS.md").write_text("# Team rules\n\nUse tabs.\n")
        os.chmod(p / "AGENTS.md", 0o600)
        s.mcp("project.register", slug="shop", display_name="shop", path=str(p))
        s.mcp("decision.record", topic="payments", decision="Use Stripe webhooks", reason="polling missed events", project_id="shop", agent="claude")
        r = s.run("export-rules")
        rep.check(r.returncode == 0 and "Stripe" in (p / "AGENTS.md").read_text(), "export-rules updates AGENTS.md", (r.stdout + r.stderr)[-200:])
        mode = stat.S_IMODE(os.stat(p / "AGENTS.md").st_mode)
        rep.check(mode == 0o600, "and keeps its permissions", oct(mode))
        os.chmod(p / "AGENTS.md", 0o640)
        s.mcp("decision.record", topic="auth", decision="JWT in httpOnly cookie", reason="XSS", project_id="shop", agent="claude")
        s.run("export-rules")
        mode = stat.S_IMODE(os.stat(p / "AGENTS.md").st_mode)
        rep.check(mode == 0o640, "on every rewrite", oct(mode))
    finally:
        s.cleanup()
    return rep.finish()


run(main)
