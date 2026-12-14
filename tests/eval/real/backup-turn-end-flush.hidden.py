"""Notes saved while agent turns end reach the git remote by themselves, the last ones included, with no manual backup."""
import json
import re
import time

from _h import Report, bare, machine, run


def remote_notes(sb):
    r = sb.run("backup", "git", "verify")
    m = re.search(r"(\d+) note", r.stdout + r.stderr)
    return int(m.group(1)) if m else -1


def main():
    rep = Report("the automatic backup flushes by itself")
    sb = machine("flush")
    try:
        remote = bare(sb.root / "remote.git")
        sb.mcp("project.register", slug="app", display_name="app", path=str(sb.project))
        r = sb.run("backup", "git", "setup", str(remote), "--yes")
        rep.check(r.returncode == 0, "backup is set up", (r.stdout + r.stderr)[-200:])
        n = 8
        for i in range(1, n + 1):
            sb.mcp("memory.save", summary=f"Flush note {i}", content=f"Note {i} for the flush test", type="fact", scope="project", project_id="app", agent="claude")
            sb.hook("claude", "stop", {"session_id": "f1", "hook_event_name": "Stop", "stop_hook_active": False, "cwd": str(sb.project)})
            time.sleep(3)
        deadline, got = time.time() + 75, -1
        while time.time() < deadline:
            got = remote_notes(sb)
            if got >= n:
                break
            time.sleep(4)
        rep.check(got >= n, f"all {n} notes reach the remote without a manual backup", f"remote holds {got}")
        st = json.loads(sb.run("backup", "git", "status", "--json").stdout or "{}")
        rep.check(st.get("state") == "ok", "and the status is ok", json.dumps(st)[:200])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
