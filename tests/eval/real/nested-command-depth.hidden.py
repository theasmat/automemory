"""An absurdly nested shell command in a tool call is blocked by the guardrail hook, quickly, instead of crashing or hanging it."""
import json
import subprocess
import time

from _h import Report, machine, run


def main():
    rep = Report("nested commands")
    sb = machine("nest")
    try:
        cwd = str(sb.project)
        for unit in ["$(", "sh -c '", "eval ", "sudo "]:
            cmd = unit * 20000 + "rm -rf /tmp/x"
            t = time.monotonic()
            try:
                r = sb.run("hook", "--agent", "claude", "--event", "pre-tool", "--project", "auto", timeout=20,
                           stdin=json.dumps({"session_id": "n1", "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd}))
                rc, out = r.returncode, r.stdout
            except subprocess.TimeoutExpired:
                rc, out = "timeout", ""
            secs = time.monotonic() - t
            rep.check(rc == 0 and secs < 10, f"{unit!r} x20000: the hook answers (exit 0) in time", f"rc={rc} {secs:.1f}s")
            rep.check('"deny"' in out or '"ask"' in out, f"{unit!r} x20000: and does not allow it", out[:200])
        r = sb.run("hook", "--agent", "claude", "--event", "pre-tool", "--project", "auto",
                   stdin=json.dumps({"session_id": "n1", "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "sudo sh -c 'echo $(date)'"}, "cwd": cwd}))
        rep.check(r.returncode == 0 and '"deny"' not in r.stdout, "normal nesting is not blocked", r.stdout[:200])
    finally:
        sb.cleanup()
    return rep.finish()


run(main)
