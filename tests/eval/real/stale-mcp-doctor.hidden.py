"""doctor names MCP servers that started before the installed binary was replaced (they keep running old code), and only those."""
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from _h import Report, run
from harness import find_binary


def main():
    rep = Report("stale MCP servers")
    tmp = Path(tempfile.mkdtemp(prefix="am-stale-mcp-"))
    exe = tmp / "automemory"
    shutil.copy(find_binary(), exe)
    (tmp / "home").mkdir()
    env = {**os.environ, "HOME": str(tmp / "home"), "AUTOMEMORY_SECRETS_BACKEND": "file"}
    doctor = lambda: (lambda r: r.stdout + r.stderr)(subprocess.run([str(exe), "doctor"], capture_output=True, text=True, env=env, cwd=tmp, timeout=60))  # noqa: E731
    old = new = None
    try:
        old = subprocess.Popen([str(exe), "mcp", "--db", str(tmp / "a.db")], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        time.sleep(8)
        out = doctor()
        rep.check(str(old.pid) not in out, "a server started after the install is not flagged", out[-300:])
        shutil.copy(find_binary(), tmp / "automemory.new")
        os.replace(tmp / "automemory.new", exe)  # an upgrade: a new file under the running server
        new = subprocess.Popen([str(exe), "mcp", "--db", str(tmp / "b.db")], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        time.sleep(1)
        out = doctor()
        rep.check(str(old.pid) in out, "after the binary is replaced, doctor names the old server's pid", out[-400:])
        rep.check(str(new.pid) not in out, "and not the server started after the replacement", out[-400:])
    finally:
        for p in (old, new):
            if p:
                p.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    return rep.finish()


run(main)
