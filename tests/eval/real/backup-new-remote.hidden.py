"""Pointing the backup at a second, empty repository sends everything to it, not only what changed since the last backup."""
import re
import shutil

from _h import Report, bare, machine, run


def main():
    rep = Report("a new remote receives everything")
    m, n = machine("remote-m"), machine("remote-n")
    try:
        r1, r2 = bare(m.root / "first.git"), bare(m.root / "second.git")
        m.mcp("project.register", slug="shop", display_name="shop", path=str(m.project))
        m.mcp("decision.record", topic="queue", decision="No background queue", reason="keep it simple", project_id="shop", agent="claude")
        r = m.run("backup", "git", "setup", str(r1), "--yes")
        rep.check(r.returncode == 0, "the first repository is set up", (r.stdout + r.stderr)[-200:])
        # the local vault folder is gone (deleted, or the database came back from a local backup on another computer)
        shutil.rmtree(m.home / ".automemory" / "vault", ignore_errors=True)
        r = m.run("backup", "git", "setup", str(r2), "--yes")
        out = r.stdout + r.stderr
        rep.check(r.returncode == 0, "the second repository is set up", out[-300:])
        phrase = re.search(r"\n\s+((?:[a-z]+ ){23}[a-z]+)\n", out)
        rep.check(phrase is not None, "setup shows the recovery phrase", out[-300:])
        if phrase:
            r = n.run("backup", "git", "restore", str(r2), "--phrase", phrase.group(1))
            listed = n.run("decision", "list").stdout
            rep.check("No background queue" in listed, "a computer restoring from the second repository has the decision", (r.stdout + r.stderr)[-300:] + listed[:200])
    finally:
        m.cleanup()
        n.cleanup()
    return rep.finish()


run(main)
