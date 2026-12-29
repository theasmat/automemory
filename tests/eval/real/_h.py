"""Shared bits for the hidden tests: a sandbox whose keys stay in a file (never the keychain), git, and an MCP call from any folder.
The harness is HEAD's tests/lib/harness.py; the binary is the one built in the agent's worktree (AUTOMEMORY_BIN)."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from harness import Report, Sandbox  # noqa: E402,F401


def machine(name):
    sb = Sandbox(name)
    sb.env.update({"AUTOMEMORY_SECRETS_BACKEND": "file", "AUTOMEMORY_DEVICE_NAME": name})
    sb.env.pop("AUTOMEMORY_KEY", None)
    return sb


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def bare(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "--bare", "-b", "main")
    return path


def mcp_in(sb, cwd, tool, agent="codex", **args):
    """One MCP tool call from a server started in `cwd` (the folder an agent would start it in)."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": agent, "version": "1"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": args}}]
    r = subprocess.run([sb.bin, "mcp", "--agent", agent], input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, cwd=cwd, env=sb.env, timeout=60)
    for line in r.stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("id") == 2:
            res = d.get("result") or {}
            return "".join(c.get("text", "") for c in res.get("content", [])) or json.dumps(d)
    return r.stdout + r.stderr


def run(main):
    sys.exit(main())
