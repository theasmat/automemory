#!/usr/bin/env python3
"""A git-ignored skill reaches a second computer through the git backup (`library link` + `backup git`), and an edit made there comes back.

Two computers = two sandboxes with their own HOME; the code travels by a bare `origin`, the backup by a bare vault remote (same code path as
GitHub over ssh). Found with it: a sync started while the session-start hook's own pass held the lock was dropped, so the edit stayed behind."""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from harness import Report, Sandbox  # noqa: E402

SKILL = "---\nname: deploy-notes\ndescription: How we deploy the shop\n---\nDeploy with `make ship`; marker heron-5531.\n"
LOOSE = "---\nname: loose\ndescription: not linked\n---\nmarker otter-118\n"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def machine(name):
    sb = Sandbox(name)
    sb.env.update({"AUTOMEMORY_SECRETS_BACKEND": "file", "AUTOMEMORY_DEVICE_NAME": name})
    sb.env.pop("AUTOMEMORY_KEY", None)
    return sb


def main():
    rep = Report("git-ignored skill through the git backup")
    a, b = machine("skill-a"), machine("skill-b")
    try:
        origin = a.root / "origin.git"
        git(a.root, "init", "-q", "--bare", "-b", "main", str(origin))
        git(a.project, "remote", "add", "origin", str(origin))
        (a.project / ".gitignore").write_text(".claude/skills/\n")
        git(a.project, "add", "-A")
        git(a.project, "commit", "-qm", "ignore skills")
        git(a.project, "push", "-q", "origin", "main")
        for name, text in [("deploy-notes", SKILL), ("loose", LOOSE)]:
            d = a.project / ".claude/skills" / name
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(text)
        rep.check(git(a.project, "status", "--porcelain") == "", "git does not see the skills (ignored)")
        a.mcp("project.register", slug="shop", display_name="shop", path=str(a.project))
        a.mcp("decision.record", topic="deploys", decision="Deploy with make ship", reason="one command", project_id="shop", agent="claude")
        r = a.run("library", "link", ".claude/skills/deploy-notes/SKILL.md", "--project")
        rep.check(r.returncode == 0, "library link takes the ignored skill", (r.stdout + r.stderr)[-300:])
        r = a.run("library", "sync")
        rep.check(r.returncode == 0 and git(a.project, "status", "--porcelain") == "", "library sync leaves git status clean", (r.stdout + r.stderr)[-300:])

        vault = a.root / "vault.git"
        git(a.root, "init", "-q", "--bare", "-b", "main", str(vault))
        r = a.run("backup", "git", "setup", str(vault), "--yes", timeout=120)
        out = r.stdout + r.stderr
        m = re.search(r"\n\s+((?:[a-z]+ ){23}[a-z]+)\n", out)
        phrase = m.group(1) if m else ""
        rep.check(r.returncode == 0 and phrase and "Verified" in out, "backup to the remote, verified", out[-400:])
        rep.check(subprocess.run(["git", "grep", "-q", "heron-5531", "main"], cwd=vault).returncode != 0, "the remote holds no plain text of the skill")

        # The second computer clones the code (no skills: git never had them) and restores the backup.
        subprocess.run(["rm", "-rf", str(b.project)], check=True)
        git(b.root, "clone", "-q", str(origin), str(b.project))
        rep.check(not (b.project / ".claude/skills").exists(), "the clone has no skills")
        r = b.run("backup", "git", "restore", str(vault), "--phrase", phrase, timeout=120)
        rep.check(r.returncode == 0, "restore on the second computer", (r.stdout + r.stderr)[-400:])
        b.run("sync", "auto", timeout=120)
        # A session start in the clone matches it to the project by its git remote and lays the linked files down.
        b.hook("claude", "boot", {"session_id": "s-b", "cwd": str(b.project)})
        b.hook("claude", "prompt", {"session_id": "s-b", "cwd": str(b.project), "prompt": "hi"})
        b.run("library", "sync", timeout=120)
        got = b.project / ".claude/skills/deploy-notes/SKILL.md"
        rep.check(got.is_file() and got.read_text() == SKILL, "the linked ignored skill arrives in place, byte for byte", str(got))
        rep.check(not (b.project / ".claude/skills/loose").exists(), "an ignored skill that was not linked does not travel")
        rep.check(git(b.project, "status", "--porcelain") == "", "git status clean on the second computer", git(b.project, "status", "--porcelain"))
        rep.check("make ship" in b.run("decision", "list").stdout, "the decision came too")

        # An edit on the second computer, right after the session start (whose background pass may still hold the vault lock), comes back.
        if got.is_file():
            got.write_text(SKILL + "Rollback: make unship.\n")
            b.run("library", "sync", timeout=120)
            r = b.run("sync", "auto", timeout=120)
            rep.check("pushed" in r.stdout, "sync waits for a running pass and sends the edit, not 'another sync is already running'", r.stdout[-200:])
            a.run("sync", "auto", timeout=120)
            a.run("library", "sync", timeout=120)
            txt = (a.project / ".claude/skills/deploy-notes/SKILL.md").read_text()
            rep.check("make unship" in txt, "the edit reaches the first computer", txt[-80:])
    finally:
        a.cleanup()
        b.cleanup()
    rep.finish()


if __name__ == "__main__":
    main()
