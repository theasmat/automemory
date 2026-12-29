"""Looking at the backup (status, doctor, verify) must never create the vault key."""
from _h import Report, machine, run


def main():
    rep = Report("looking creates no vault key")
    a = machine("look")
    try:
        a.mcp("project.register", slug="shop", display_name="shop", path=str(a.project))
        a.run("backup", "git", "status")
        a.run("doctor")
        a.run("backup", "git", "status", "--json")
        r = a.run("backup", "git", "verify")
        rep.check(r.returncode != 0, "verify without a backup fails")
        key = a.home / ".automemory" / "master.key"
        rep.check(not key.exists(), "status, doctor and verify leave no vault key behind", str(key))
    finally:
        a.cleanup()
    return rep.finish()


run(main)
