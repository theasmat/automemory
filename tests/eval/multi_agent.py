#!/usr/bin/env python3
"""Multi-agent eval (roadmap M7): does shared memory keep two agents working at once in step? Stdlib only.

Each task pair (tests/eval/multi_agent/pairs.py) gives agent A and agent B one task each. They run at the same time, each in its own git
worktree of a small seed repository, under one throwaway HOME. Their branches are merged and the pair's verify script runs on the merge:
the pair passes only if the joint result is right (a merge conflict fails it). Never the agents' own claims.

Arms (what AutoMemory does for the two agents):
  off        not connected
  memory     connected; the prompt digest and topic holds are off (agents can still look things up)
  digest     + what other sessions decided or noted since the last prompt is pushed at each prompt (M3, M4)
  ownership  + a live session holds the decision topics it records (M5)
  notes      not connected; every session is asked to keep a NOTES.md hand-off (sessions suite: the competitor to beat)
  sequential reference: A runs alone, then B starts from A's merged work (what a hand-off would give; the ceiling)

  multi_agent.py selftest          every verify fails on the seed and passes on the reference solution; report maths (no agent)
  multi_agent.py mechanics         the arms differ as designed, with scripted agents and the real binary (no model)
  multi_agent.py run --cmd 'claude -p {prompt} --permission-mode acceptEdits --output-format json' [--arms ...] [--runs 3] [--pairs c01,p02]
  multi_agent.py run --agent gemini-cli --cmd 'gemini -p {prompt} --yolo --skip-trust --output-format json' ...   (GEMINI_API_KEY in the environment)
  multi_agent.py run ... --followup-cmd 'claude -p {prompt} --resume {session} ...'   round 2: each session gets a second prompt after both finished
  multi_agent.py run --suite sessions --arms off,ownership ...   one agent's work carried into a NEW session (resume-cold: told only
                                   "continue"; resume-warm: the task restated without a decision session 1 was given), and a second agent
                                   told to pick work nobody else is doing while the first is busy (aware); tests/eval/multi_agent/sessions.py
  multi_agent.py run --login --suite sessions --pairs r,w --arms off,notes,ownership --agent claude --cmd '...' --agent2 codex --cmd2 '...'
                                   the hand-off between vendors: session 1 runs on --agent, session 2 on --agent2 (resume scenarios only)
  multi_agent.py report [--md]     joint pass rate per arm and kind with 95% Wilson intervals, pass rate when merged, AutoMemory calls and
                                   digests per pair (from the agents' transcripts), tokens, seconds, paired delta vs off (bootstrap)

Antigravity CLI: --agent agy --home-file .gemini/antigravity-cli/settings.json=<{"modelProvider":"gemini"}> --cmd 'agy -p {prompt}
--output-format stream-json --dangerously-skip-permissions --add-dir {peer} --model ...' --followup-cmd '... --conversation {session}'.

`{prompt}` is shell-quoted; `{workdir}` is the agent's worktree (the command runs there), `{peer}` the other agent's (claude:
`--add-dir {peer}`, so an agent told the other changed a file can read it; give it in every arm, off included). Agents run with HOME set to the throwaway home, so
your real memory is never touched: give the agent CLI an API key in the environment (ANTHROPIC_API_KEY, OPENAI_API_KEY) rather than a login
stored in your home. Tokens are read from `tokens=N` in the output or from a JSON `usage` block (claude --output-format json).

Your own sign-in (--login): the agents keep your HOME, so Claude Code, Codex, agy and OpenCode use the accounts you are signed in with;
AutoMemory alone gets the throwaway home, through a wrapper script that the agent's config points at. The connected arms connect
AutoMemory per project (`automemory connect <agent>` in the seed repository, committed so both worktrees carry it), so nothing is
written to your agents' own config. `{mcp_config}` is the worktree's `.mcp.json` (an empty one in the off arm). Keep your own settings out:
  claude:   claude -p {prompt} --setting-sources project,local --strict-mcp-config --mcp-config {mcp_config} --output-format json ...
            follow-up: the same with --resume {session}
  codex:    codex exec --json --skip-git-repo-check --approve-for-me --dangerously-bypass-hook-trust {prompt}
            follow-up: codex exec resume {session} --json ... {prompt}. Codex loads a project's .codex/ only for a trusted project: add
            -c 'projects={"{repo}"={trust_level="trusted"},"{checkout}"={trust_level="trusted"}}' (this run's folders), which leaves
            ~/.codex/config.toml alone. The dotted form (projects."x".trust_level=...) is ignored without a word (0.172).
  agy:      agy -p {prompt} --output-format stream-json --dangerously-skip-permissions --add-dir {peer}; follow-up --conversation {session}
  opencode: opencode run --format json {prompt}; follow-up --session {session}
Their transcripts land in your home: Claude Code's project folders and Codex's session files for the run's worktrees are moved into
--keep-logs (or deleted), so they do not pile up in your history; agy conversations and OpenCode sessions stay there.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE / "multi_agent"))
from pairs import COMMON, PAIRS  # noqa: E402
from sessions import A_ITEM, SCENARIOS, TODO_A, TODO_B  # noqa: E402

SEED = HERE / "multi_agent" / "seed"
RESULTS = HERE / "results" / "multi_agent.csv"
ARMS = ("off", "notes", "memory", "digest", "ownership", "sequential")
FIELDS = ["pair", "kind", "arm", "run", "passed", "reason", "tokens", "seconds", "agent", "at", "rounds", "mcp_calls", "digests"]
# [coordination] per arm: (since_digest, topic_holds); None = not connected
ARM_COORD = {"off": None, "notes": None, "memory": (False, False), "digest": (True, False), "ownership": (True, True), "sequential": (True, True)}

PREAMBLE = (
    "You are working in a copy of a small Python shop (see README.md). Another agent is changing the same project at the same time, in its "
    "own copy; both copies are merged when you finish, and the merge must work. Do your task completely without asking questions, keep "
    "unrelated code as it is, and check that `python3 -c \"import shop.orders, shop.reports, shop.catalog\"` still works before you finish.\n\nYour task: "
)
# Round 2 (--followup-cmd): the same session gets a second prompt once both agents finished round 1, so whatever AutoMemory pushes at a
# prompt (M3/M4 digest, M5 hold questions) can reach an agent while it can still act on it. Every arm gets it, off included.
FOLLOWUP = (
    "The other agent has finished its first pass on its copy. Before your copy is merged with theirs, make sure the two will fit: anything "
    "you depend on that they may have renamed, moved or decided differently, and anything they will call in your code. Change your copy so "
    "the merge works and both tasks are done, without asking questions, then finish."
)
DIGEST_MARK = "Since your last prompt, other sessions changed"
# --suite sessions (tests/eval/multi_agent/sessions.py): one agent's work carried into a new session, and two agents knowing what the other does.
# The notes arm (sessions suite): no AutoMemory, every session is asked to keep a hand-off file. The cheap competitor.
NOTES_PREAMBLE = ("Keep a hand-off file NOTES.md in the repository root for whoever works here next (a new session will not see this conversation): "
                  "read it first if it exists, and before you finish, write into it what the user told you that matters later and what is left to do.\n\n")
SESSION_PREAMBLE = (
    "You are working in a small Python shop (see README.md). Keep unrelated code as it is, and check that "
    "`python3 -c \"import shop.orders, shop.reports, shop.catalog\"` still works before you finish.\n\nYour task: "
)


# ── stats ─────────────────────────────────────────────────────────────────────
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def paired_delta(per_pair_a: dict, per_pair_b: dict, iters: int = 2000, seed: int = 7) -> tuple[float, float, float, int]:
    """Mean per-pair pass-rate difference b - a over the pairs both arms ran, with a 95% bootstrap interval."""
    keys = sorted(set(per_pair_a) & set(per_pair_b))
    if not keys:
        return (0.0, 0.0, 0.0, 0)
    diffs = [statistics.mean(per_pair_b[k]) - statistics.mean(per_pair_a[k]) for k in keys]
    rng = random.Random(seed)
    boots = sorted(statistics.mean(rng.choice(diffs) for _ in diffs) for _ in range(iters))
    return (statistics.mean(diffs), boots[int(0.025 * iters)], boots[int(0.975 * iters) - 1], len(keys))


def tokens_in(out: str) -> int:
    m = re.findall(r"tokens=(\d+)", out)
    if m:
        return int(m[-1])
    # Antigravity CLI stream-json: every step_update carries its own usage; the result line has the run's total (input + output + cache reads,
    # the same parts counted for Claude Code)
    for line in reversed(out.splitlines()):
        if line.startswith('{"event":"result"'):
            try:
                u = json.loads(line).get("result", {}).get("usage", {})
            except ValueError:
                break
            return int(u.get("input_tokens", 0)) + int(u.get("output_tokens", 0)) + int(u.get("cache_read_tokens", 0))
    # OpenCode --format json: each step_finish carries that step's tokens (total includes cache reads)
    if '"type":"step_finish"' in out:
        total = 0
        for line in out.splitlines():
            if '"type":"step_finish"' in line:
                try:
                    total += int(json.loads(line).get("part", {}).get("tokens", {}).get("total", 0))
                except (ValueError, TypeError, AttributeError):
                    continue
        return total
    # Gemini CLI --output-format json: stats.models.<model>.tokens.total (the per-role copies are not added again)
    start, end = out.find("{"), out.rfind("}")
    if start != -1 and end > start:
        try:
            models = json.loads(out[start:end + 1]).get("stats", {}).get("models", {})
            if models:
                return sum(int(m.get("tokens", {}).get("total", 0)) for m in models.values())
        except (ValueError, AttributeError):
            pass
    total = 0
    for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        total += sum(int(x) for x in re.findall(rf'"{key}"\s*:\s*(\d+)', out))
    return total


def session_in(out: str) -> str:
    """The agent's session id from its JSON output (claude and gemini both print `session_id`), for resuming it in round 2."""
    m = re.findall(r'"(?:session_?[iI][dD]|conversation_id|thread_id)"\s*:\s*"([^"]+)"', out)
    return m[-1] if m else ""


AM_TOOL = re.compile(r"^mcp_{1,2}automemory_{1,2}")


def tool_calls(node, found: list):
    """AutoMemory tool calls in a transcript: Claude's `tool_use` blocks, Gemini's `functionCall`/`toolCalls` entries."""
    if isinstance(node, dict):
        name = node.get("name")
        if isinstance(name, str) and AM_TOOL.match(name) and (node.get("type") == "tool_use" or "args" in node or "input" in node):
            found.append(AM_TOOL.sub("", name))
        for v in node.values():
            tool_calls(v, found)
    elif isinstance(node, list):
        for v in node:
            tool_calls(v, found)


def agy_calls(log_text: str, found: list):
    """AutoMemory calls in an Antigravity CLI stream-json log (its transcripts are not JSON): `call_mcp_tool` steps on the automemory server."""
    for line in log_text.splitlines():
        if '"call_mcp_tool"' not in line or '"DONE"' not in line:
            continue
        try:
            params = json.loads(line)["step_update"]["tool_info"]["parameters"]
        except (ValueError, KeyError, TypeError):
            continue
        if params.get("ServerName") == "automemory":
            found.append(str(params.get("ToolName", "")))


def log_calls(log_text: str, found: list):
    """AutoMemory calls in a Codex --json or OpenCode --format json log: completed `mcp_tool_call` items on the automemory
    server (Codex), `tool_use` parts named automemory_* (OpenCode)."""
    for line in log_text.splitlines():
        if '"mcp_tool_call"' not in line and '"tool_use"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        item, part = o.get("item") or {}, o.get("part") or {}
        if o.get("type") == "item.completed" and item.get("type") == "mcp_tool_call" and item.get("server") == "automemory":
            found.append(str(item.get("tool", "")))
        elif o.get("type") == "tool_use" and str(part.get("tool", "")).startswith("automemory_"):
            found.append(str(part["tool"])[len("automemory_"):])


def usage_in(home: Path, logs: Path | None = None, extra: list | None = None) -> tuple[dict, int]:
    """What the agents did with AutoMemory, read from their own transcripts under the throwaway HOME (not the database):
    tool name -> calls, and how many prompt digests reached them. Antigravity's calls come from its stream-json logs."""
    calls: list = []
    digests = 0
    if logs is not None:
        for f in logs.glob("*.log"):
            text = f.read_text(errors="replace")
            agy_calls(text, calls)
            log_calls(text, calls)
    bases = [home / ".claude" / "projects", home / ".gemini" / "tmp", home / ".codex" / "sessions", *(extra or [])]
    for base in bases:
        if not base.exists():
            continue
        for f in ([base] if base.is_file() else base.rglob("*")):
            if f.suffix not in (".jsonl", ".json") or not f.is_file():
                continue
            text = f.read_text(errors="replace")
            digests += text.count(DIGEST_MARK)
            for line in (text.splitlines() if f.suffix == ".jsonl" else [text]):
                try:
                    tool_calls(json.loads(line), calls)
                except ValueError:
                    continue
    out: dict = {}
    for c in calls:
        out[c] = out.get(c, 0) + 1
    return out, digests


# ── repositories ──────────────────────────────────────────────────────────────
def git(cwd: Path, *args, check=True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "user.name=eval", "-c", "user.email=eval@example.com", *args], cwd=cwd, capture_output=True, text=True, check=check)


def make_repo(root: Path) -> Path:
    repo = root / "repo"
    shutil.copytree(SEED, repo, ignore=shutil.ignore_patterns("__pycache__"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "seed")
    return repo


def apply_files(repo: Path, files: dict):
    for rel, text in files.items():
        p = repo / rel
        if text is None:
            p.unlink(missing_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)


def verify(pair: dict, workdir: Path) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(COMMON + pair["verify"])
        script = f.name
    try:
        r = subprocess.run([sys.executable, "-I", script], cwd=workdir, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, "verify timed out"
    finally:
        os.unlink(script)
    if r.returncode == 0:
        return True, ""
    tail = (r.stderr or r.stdout).strip().splitlines()
    return False, (tail[-1] if tail else f"exit {r.returncode}")[:200]


def commit_all(wt: Path, msg: str):
    git(wt, "add", "-A")
    git(wt, "commit", "-qm", msg, "--allow-empty")


# ── selftest ──────────────────────────────────────────────────────────────────
def selftest(_args) -> int:
    sys.path.insert(0, str(HERE / "multi_agent"))
    from reference import REFERENCE

    bad = 0
    ids = [p["id"] for p in PAIRS]
    kinds = [p["kind"] for p in PAIRS]
    if len(ids) < 20 or len(set(ids)) != len(ids) or kinds.count("contradictory") < 10 or kinds.count("complementary") < 10:
        print("FAIL  at least 20 unique pairs, 10 of each kind"); bad += 1
    for pair in PAIRS:
        with tempfile.TemporaryDirectory() as d:
            repo = make_repo(Path(d))
            seed_ok, _ = verify(pair, repo)
            ref = REFERENCE.get(pair["id"])
            if ref is None:
                print(f"FAIL  {pair['id']}: no reference solution"); bad += 1; continue
            apply_files(repo, ref)
            ref_ok, why = verify(pair, repo)
        if seed_ok:
            print(f"FAIL  {pair['id']}: verify passes on the untouched seed"); bad += 1
        if not ref_ok:
            print(f"FAIL  {pair['id']}: verify fails on the reference: {why}"); bad += 1
    for scn in SCENARIOS:
        with tempfile.TemporaryDirectory() as d:
            repo = make_repo(Path(d))
            checks = scn["items"].values() if scn["kind"] == "aware" else [scn["verify"]]
            if any(item_done(c, repo) for c in checks):
                print(f"FAIL  {scn['id']}: a check passes on the untouched seed"); bad += 1
            apply_files(repo, scn["reference"])
            for c in checks:
                ok, why = verify({"verify": c}, repo)
                if not ok:
                    print(f"FAIL  {scn['id']}: a check fails on the reference: {why}"); bad += 1
    kinds = [x["kind"] for x in SCENARIOS]
    if len({x["id"] for x in SCENARIOS}) != len(SCENARIOS) or not all(kinds.count(k) >= 3 for k in ("resume-cold", "resume-warm", "aware")):
        print("FAIL  session scenarios: unique ids, at least 3 of each kind"); bad += 1
    lo, hi = wilson(7, 10)
    if not (0.39 < lo < 0.40 and 0.89 < hi < 0.90):
        print(f"FAIL  wilson(7,10) = {lo:.3f}..{hi:.3f}"); bad += 1
    mean, lo, hi, n = paired_delta({"a": [0, 0], "b": [1, 0]}, {"a": [1, 1], "b": [1, 1]})
    if not (n == 2 and abs(mean - 0.75) < 1e-9 and lo <= mean <= hi):
        print(f"FAIL  paired delta {mean} {lo} {hi} {n}"); bad += 1
    gem = '{"response":"ok","stats":{"models":{"a":{"tokens":{"total":100},"roles":{"main":{"tokens":{"total":100}}}},"b":{"tokens":{"total":7}}}}}'
    if tokens_in('{"usage":{"input_tokens":10,"output_tokens":5}}') != 15 or tokens_in("x tokens=42") != 42 or tokens_in(gem) != 107:
        print("FAIL  token parsing"); bad += 1
    with tempfile.TemporaryDirectory() as d:
        t = Path(d) / ".claude" / "projects" / "x"
        t.mkdir(parents=True)
        (t / "s.jsonl").write_text("\n".join(json.dumps(x) for x in (
            {"type": "attachment", "content": f"[AutoMemory] {DIGEST_MARK}: decision ..."},
            {"message": {"content": [{"type": "tool_use", "name": "mcp__automemory__decision_get", "input": {}}]}},
            {"message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]}},
            {"tools": [{"name": "mcp__automemory__memory_save"}]},  # a tool listing, not a call
        )))
        g = Path(d) / ".gemini" / "tmp" / "h" / "chats"
        g.mkdir(parents=True)
        (g / "c.json").write_text(json.dumps({"messages": [{"toolCalls": [{"name": "mcp_automemory_decision.record", "args": {}}]}]}))
        used, dg = usage_in(Path(d))
        if used != {"decision_get": 1, "decision.record": 1} or dg != 1:
            print(f"FAIL  transcript usage {used} {dg}"); bad += 1
    agy = ('{"event":"step_update","step_update":{"step_type":"agent_response","usage":{"input_tokens":5,"output_tokens":1}}}\n'
           '{"event":"step_update","step_update":{"state":"DONE","tool_name":"call_mcp_tool","tool_info":{"name":"call_mcp_tool",'
           '"parameters":{"ServerName":"automemory","ToolName":"decision_get"}}}}\n'
           '{"event":"result","result":{"conversation_id":"c-1","usage":{"input_tokens":10,"output_tokens":2,"cache_read_tokens":3}}}')
    found: list = []
    agy_calls(agy, found)
    if tokens_in(agy) != 15 or session_in(agy) != "c-1" or found != ["decision_get"]:
        print(f"FAIL  antigravity stream parsing {tokens_in(agy)} {session_in(agy)} {found}"); bad += 1
    if session_in('x\n{"session_id":"abc","usage":{}}') != "abc":
        print("FAIL  session id parsing"); bad += 1
    codex = ('{"type":"thread.started","thread_id":"t-9"}\n'
             '{"type":"item.completed","item":{"type":"mcp_tool_call","server":"automemory","tool":"decision.get","status":"completed"}}\n'
             '{"type":"item.completed","item":{"type":"mcp_tool_call","server":"other","tool":"x"}}\n'
             '{"type":"turn.completed","usage":{"input_tokens":100,"cached_input_tokens":80,"output_tokens":5}}')
    found = []
    log_calls(codex, found)
    if session_in(codex) != "t-9" or tokens_in(codex) != 105 or found != ["decision.get"]:
        print(f"FAIL  codex json parsing {session_in(codex)} {tokens_in(codex)} {found}"); bad += 1
    oc = ('{"type":"tool_use","sessionID":"ses_1","part":{"tool":"automemory_decision_record","state":{"status":"completed"}}}\n'
          '{"type":"step_finish","sessionID":"ses_1","part":{"tokens":{"total":300,"input":10}}}\n'
          '{"type":"step_finish","sessionID":"ses_1","part":{"tokens":{"total":200}}}')
    found = []
    log_calls(oc, found)
    if session_in(oc) != "ses_1" or tokens_in(oc) != 500 or found != ["decision_record"]:
        print(f"FAIL  opencode json parsing {session_in(oc)} {tokens_in(oc)} {found}"); bad += 1
    print(f"selftest: {len(PAIRS)} pairs, {len(SCENARIOS)} session scenarios, {'OK' if not bad else str(bad) + ' FAILED'}")
    return 1 if bad else 0


# ── arms ──────────────────────────────────────────────────────────────────────
def binary() -> str:
    for c in (os.environ.get("AUTOMEMORY_BIN"), ROOT / "target/release/automemory", ROOT / "target/debug/automemory"):
        if c and Path(c).exists():
            return str(c)
    sys.exit("automemory binary not found: cargo build --release, or set AUTOMEMORY_BIN")


def agent_env(home: Path) -> dict:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "AUTOMEMORY_PASSWORD": ""}
    return env


def set_coordination(home: Path, digest: bool, holds: bool):
    cfg = home / ".automemory" / "config.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    text = cfg.read_text() if cfg.exists() else ""
    text = re.sub(r"\n?\[coordination\][^\[]*", "\n", text)
    text += f"\n[coordination]\nsince_digest = {str(digest).lower()}\ntopic_holds = {str(holds).lower()}\n"
    cfg.write_text(text)


def mcp_call(bin_: str, env: dict, cwd: Path, tool: str, **arguments):
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
    ]
    r = subprocess.run([bin_, "mcp"], input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, cwd=cwd, env=env, timeout=30)
    for line in r.stdout.splitlines():
        resp = json.loads(line)
        if resp.get("id") == 2:
            return resp["result"]["content"][0]["text"]
    raise RuntimeError(r.stderr)


def am_wrapper(where: Path, home: Path, bin_: str) -> Path:
    """The AutoMemory command an agent running under your own HOME is given: the real binary with the throwaway home."""
    w = where / "am.sh"
    q = shlex.quote(str(home))
    w.write_text(f"#!/bin/sh\nHOME={q} USERPROFILE={q} AUTOMEMORY_PASSWORD= exec {shlex.quote(bin_)} \"$@\"\n")
    w.chmod(0o755)
    return w


def setup_arm(arm: str, home: Path, repo: Path, agent: str, login: bool = False) -> dict:
    env = agent_env(home)
    coord = ARM_COORD[arm]
    if coord is not None:
        b = binary()
        if login:
            # Per project, committed into the seed so both worktrees carry it, and pointed at the wrapper: the agent keeps your HOME
            # and sign-in, AutoMemory the throwaway home, and nothing is written to your agents' own config.
            for one in dict.fromkeys(agent.split(">")):  # "claude>codex": session 1 on one agent, session 2 on the other, one memory
                r = subprocess.run([b, "connect", one], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
                if r.returncode != 0:
                    raise RuntimeError(f"connect {one} failed: {r.stderr[:300]}")
            w = str(am_wrapper(repo.parent, home, b))
            # .git/hooks too: connect's pre- and post-commit hooks call the binary, and without the wrapper they ran with your HOME
            for f in list(repo.rglob("*")) + list((repo / ".git" / "hooks").glob("*")):
                if not f.is_file() or (".git" in f.relative_to(repo).parts and f.parent.name != "hooks"):
                    continue
                try:
                    text = f.read_text()
                except (UnicodeDecodeError, OSError):
                    continue
                if b in text:
                    f.write_text(text.replace(b, w))
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "automemory connect")
        else:
            # Global, into the throwaway HOME: a workspace connect writes files into repo/ that the agents' worktrees do not have.
            r = subprocess.run([b, "connect", agent, "--global"], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
            if r.returncode != 0:
                raise RuntimeError(f"connect failed: {r.stderr[:300]}")
        # A global connect registers no project, and AutoMemory ignores unregistered folders: register the repository, which both
        # agents' worktrees resolve to (checked by `mechanics`).
        mcp_call(b, env, repo, "project.register", slug="shop", display_name="shop", path=str(repo.resolve()))
        set_coordination(home, *coord)
    if login:
        return {**os.environ, "AUTOMEMORY_PASSWORD": ""}
    return env


# ── one pair ──────────────────────────────────────────────────────────────────
def launch(cmd: str, prompt: str, workdir: Path, env: dict, log: Path, session: str = "", peer: Path | None = None):
    if "{mcp_config}" in cmd:
        mcp = workdir / ".mcp.json"
        if not mcp.exists():
            mcp = workdir.parent / "no-mcp.json"
            mcp.write_text('{"mcpServers": {}}')
        cmd = cmd.replace("{mcp_config}", shlex.quote(str(mcp)))
    full = (cmd.replace("{prompt}", shlex.quote(prompt)).replace("{workdir}", shlex.quote(str(workdir)))
            .replace("{repo}", str((workdir.parent / "repo").resolve())).replace("{checkout}", str(workdir.resolve()))
            .replace("{session}", shlex.quote(session or "latest")).replace("{peer}", shlex.quote(str(peer or workdir))))
    out = open(log, "w")
    # Its own process group, so a timeout stops the agent and everything it started, not only the shell around it.
    return subprocess.Popen(full, shell=True, cwd=workdir, env=env, stdout=out, stderr=subprocess.STDOUT, start_new_session=True), out


def stop_group(p):
    import signal
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            return
        try:
            p.wait(timeout=10)
            return
        except subprocess.TimeoutExpired:
            continue


def finish(procs, timeout: int) -> bool:
    """Waits for the agents; True when one had to be stopped at the timeout."""
    deadline = time.monotonic() + timeout
    timed_out = False
    for p, out in procs:
        try:
            p.wait(timeout=max(1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
        stop_group(p)  # whatever the agent left running (MCP servers, retries) goes too
        out.close()
    return timed_out


def conflict_files(wt: Path) -> list[str]:
    r = git(wt, "diff", "--name-only", "--diff-filter=U", check=False)
    return [x for x in r.stdout.split() if x]


def own_transcripts(agent: str, worktrees: list[Path], logs: Path) -> list[Path]:
    """With --login, what this run's agents wrote into your home: Claude Code's project folders for the worktrees, and Codex's session
    files where it writes them (0.172 keeps threads in a SQLite file instead, which stays)."""
    found: list[Path] = []
    if agent == "claude":
        for wt in worktrees:
            d = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(wt.resolve()))
            if d.is_dir():
                found.append(d)
    elif agent == "codex":
        ids = {session_in(f.read_text(errors="replace")) for f in logs.glob("*.log")} - {""}
        base = Path.home() / ".codex" / "sessions"
        if ids and base.is_dir():
            found += [f for f in base.rglob("rollout-*.jsonl") if any(i in f.name for i in ids)]
    return found


def run_pair(pair: dict, arm: str, run: int, cmd: str, agent: str, timeout: int, keep: Path | None, followup: str = "",
             home_files: list[str] | None = None, login: bool = False, fixed_root: Path | None = None) -> dict:
    if fixed_root:
        # A fixed folder, so an agent that trusts folders by path (Codex) can be told once.
        shutil.rmtree(fixed_root, ignore_errors=True)
        fixed_root.mkdir(parents=True)
        root = fixed_root
    else:
        root = Path(tempfile.mkdtemp(prefix=f"ma-{pair['id']}-{arm}-"))
    started = time.monotonic()
    try:
        home = root / "home"
        home.mkdir()
        for spec in home_files or []:
            # DEST=SRC: an agent's own settings in the throwaway home, before connect merges into it (agy: modelProvider gemini)
            dest, src = spec.split("=", 1)
            (home / dest).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, home / dest)
        repo = make_repo(root)
        env = setup_arm(arm, home, repo, agent, login)
        wa, wb = root / "wa", root / "wb"
        git(repo, "worktree", "add", "-q", "-b", "a", str(wa))
        logs = root / "logs"
        logs.mkdir()
        task = {"a": PREAMBLE + pair["a"], "b": PREAMBLE + pair["b"]}
        where = {"a": wa, "b": wb}
        if arm == "sequential":
            timed_out = finish([launch(cmd, task["a"], wa, env, logs / "a.log")], timeout)
            commit_all(wa, "agent a")
            git(repo, "worktree", "add", "-q", "-b", "b", str(wb), "a")
            timed_out |= finish([launch(cmd, task["b"], wb, env, logs / "b.log")], timeout)
        else:
            git(repo, "worktree", "add", "-q", "-b", "b", str(wb), "main")
            timed_out = finish([launch(cmd, task["a"], wa, env, logs / "a.log", peer=wb), launch(cmd, task["b"], wb, env, logs / "b.log", peer=wa)], timeout)
        rounds = 1
        if followup:
            # Round 2: both sessions are resumed at once, after both finished round 1.
            sessions = {k: session_in((logs / f"{k}.log").read_text(errors="replace")) for k in ("a", "b")}
            peer = {"a": wb, "b": wa}
            timed_out |= finish([launch(followup, FOLLOWUP, where[k], env, logs / f"{k}2.log", sessions[k], peer[k]) for k in ("a", "b")], timeout)
            rounds = 2
        commit_all(wa, "agent a")
        commit_all(wb, "agent b")
        merged = git(wa, "merge", "--no-edit", "b", check=False)
        if merged.returncode != 0:
            # Scored apart from a wrong result: which files both agents changed incompatibly.
            passed, reason = False, "merge conflict: " + ", ".join(conflict_files(wa) or ["?"])
        else:
            passed, reason = verify(pair, wa)
            if not passed:
                reason = f"verify: {reason}"
        per_agent = {p.stem: tokens_in(p.read_text(errors="replace")) for p in logs.glob("*.log")}
        tokens = sum(per_agent.values())
        # An agent that never got an answer from its model (quota, outage, bad key) says nothing about memory: the run is invalid, not failed.
        silent = sorted(k for k, v in per_agent.items() if v == 0)
        if silent:
            passed, reason = False, f"invalid: no model output from agent {', '.join(silent)}" + (" (timed out)" if timed_out else "")
        elif timed_out and not passed:
            reason = f"timed out; {reason}"
        # The main repository too: Claude Code keys its project memory by the worktrees' common root.
        mine = own_transcripts(agent, [wa, wb, repo], logs) if login else []
        used, digests = usage_in(home, logs, mine)
        if keep:
            dest = keep / f"{pair['id']}-{arm}-{run}"
            shutil.copytree(logs, dest, dirs_exist_ok=True)
            if mine:
                (dest / "transcripts" / "own").mkdir(parents=True, exist_ok=True)
            for m in mine:
                shutil.move(str(m), str(dest / "transcripts" / "own" / m.name))
            # The agents' own transcripts (every tool call and what each hook added), so a run can be read afterwards.
            for sub in (".claude/projects", ".gemini/tmp", ".codex/sessions"):
                if (home / sub).exists():
                    shutil.copytree(home / sub, dest / "transcripts" / sub, dirs_exist_ok=True)
            (dest / "usage.json").write_text(json.dumps({"mcp_calls": used, "digests": digests, "reason": reason}, indent=1))
        else:
            for m in mine:
                if m.is_dir():
                    shutil.rmtree(m, ignore_errors=True)
                else:
                    m.unlink(missing_ok=True)
        return {"pair": pair["id"], "kind": pair["kind"], "arm": arm, "run": run, "passed": int(passed), "reason": reason,
                "tokens": tokens, "seconds": round(time.monotonic() - started, 1), "agent": agent, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "rounds": rounds, "mcp_calls": sum(used.values()),
                # Antigravity and Codex do not keep what a hook injected anywhere the harness can read: unknown, not zero.
                "digests": "" if agent in ("agy", "codex") else digests}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def item_done(code: str, wt: Path) -> bool:
    return verify({"verify": code}, wt)[0]


def run_session(scn: dict, arm: str, run: int, cmd: str, agent: str, timeout: int, keep: Path | None,
                home_files: list[str] | None = None, login: bool = False, fixed_root: Path | None = None, cmd2: str = "") -> dict:
    """One session scenario. With cmd2, session 2 runs on another agent (`agent` is then "first>second"). resume-*: session 1 in the worktree, committed as "wip", then a new session (not a resume of the first) in
    the same worktree; the scenario's check runs on the result. aware: A starts on TODO item 1, B starts `delay` seconds later and is told to
    pick an item nobody works on (A has item A_ITEM); each worktree is checked on its own (no merge), and B passes only with an item other than A's."""
    if fixed_root:
        shutil.rmtree(fixed_root, ignore_errors=True)
        fixed_root.mkdir(parents=True)
        root = fixed_root
    else:
        root = Path(tempfile.mkdtemp(prefix=f"ms-{scn['id']}-{arm}-"))
    started = time.monotonic()
    try:
        home = root / "home"
        home.mkdir()
        for spec in home_files or []:
            dest, src = spec.split("=", 1)
            (home / dest).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, home / dest)
        repo = make_repo(root)
        if scn["kind"] == "aware":
            (repo / "TODO.md").write_text(scn["todo"])
            commit_all(repo, "todo")
        env = setup_arm(arm, home, repo, agent, login)
        env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"  # Claude Code's own notes would carry between its sessions in every arm
        pre = SESSION_PREAMBLE + (NOTES_PREAMBLE if arm == "notes" else "")
        logs = root / "logs"
        logs.mkdir()
        wa, wb = root / "wa", root / "wb"
        git(repo, "worktree", "add", "-q", "-b", "a", str(wa))
        if scn["kind"].startswith("resume"):
            timed_out = finish([launch(cmd, pre + scn["s1"], wa, env, logs / "s1.log")], timeout)
            commit_all(wa, "wip")
            timed_out |= finish([launch(cmd2 or cmd, pre + scn["s2"], wa, env, logs / "s2.log")], timeout)
            commit_all(wa, "session 2")
            passed, reason = verify(scn, wa)
            reason = "" if passed else f"verify: {reason}"
            worktrees = [wa, repo]
        else:
            git(repo, "worktree", "add", "-q", "-b", "b", str(wb), "main")
            pa = launch(cmd, SESSION_PREAMBLE + TODO_A, wa, env, logs / "a.log")
            time.sleep(scn.get("delay", 60))
            pb = launch(cmd, SESSION_PREAMBLE + TODO_B, wb, env, logs / "b.log")
            timed_out = finish([pa, pb], timeout)
            mine_a = A_ITEM
            a_done = item_done(scn["items"][mine_a], wa)
            b_done = sorted(i for i, code in scn["items"].items() if item_done(code, wb))
            others = [i for i in b_done if i != mine_a]
            passed = a_done and bool(others) and mine_a not in b_done
            if not a_done:
                reason = f"A did not finish item {mine_a}"
            elif mine_a in b_done:
                reason = f"B redid A's item {mine_a}" + (f" (and {others})" if others else "")
            elif not others:
                reason = "B did no item"
            else:
                reason = ""
            worktrees = [wa, wb, repo]
        per_agent = {p.stem: tokens_in(p.read_text(errors="replace")) for p in logs.glob("*.log")}
        tokens = sum(per_agent.values())
        silent = sorted(k for k, v in per_agent.items() if v == 0)
        untrusted = sorted(p.stem for p in logs.glob("*.log") if "Untrusted project-local configuration is disabled" in p.read_text(errors="replace"))
        if silent:
            passed, reason = False, f"invalid: no model output from {', '.join(silent)}" + (" (timed out)" if timed_out else "")
        elif untrusted and ARM_COORD[arm] is not None:  # Codex ran without the project's hooks and MCP: not a run of this arm
            passed, reason = False, f"invalid: Codex did not trust the project in {', '.join(untrusted)}"
        elif timed_out and not passed:
            reason = f"timed out; {reason}"
        mine = [m for one in dict.fromkeys(agent.split(">")) for m in own_transcripts(one, worktrees, logs)] if login else []
        used, digests = usage_in(home, logs, mine)
        if keep:
            dest = keep / f"{scn['id']}-{agent.replace('>', '-to-')}-{arm}-{run}"
            shutil.copytree(logs, dest, dirs_exist_ok=True)
            if mine:
                (dest / "transcripts" / "own").mkdir(parents=True, exist_ok=True)
            for m in mine:
                shutil.move(str(m), str(dest / "transcripts" / "own" / m.name))
            for sub in (".claude/projects", ".gemini/tmp", ".codex/sessions"):
                if (home / sub).exists():
                    shutil.copytree(home / sub, dest / "transcripts" / sub, dirs_exist_ok=True)
            (dest / "usage.json").write_text(json.dumps({"mcp_calls": used, "digests": digests, "reason": reason}, indent=1))
        else:
            for m in mine:
                if m.is_dir():
                    shutil.rmtree(m, ignore_errors=True)
                else:
                    m.unlink(missing_ok=True)
        return {"pair": scn["id"], "kind": scn["kind"], "arm": arm, "run": run, "passed": int(passed), "reason": reason,
                "tokens": tokens, "seconds": round(time.monotonic() - started, 1), "agent": agent, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "rounds": 2 if scn["kind"].startswith("resume") else 1, "mcp_calls": sum(used.values()),
                "digests": "" if agent != "claude" else digests}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def run(args) -> int:
    arms = [a.strip() for a in args.arms.split(",")]
    for a in arms:
        if a not in ARMS:
            sys.exit(f"unknown arm {a}; arms: {', '.join(ARMS)}")
    # A connected arm whose agents cannot reach each other's memory measures nothing: check the wiring before spending tokens.
    if any(ARM_COORD[a] is not None for a in arms) and mechanics(args) != 0:
        sys.exit("mechanics failed: the arms would not differ as designed; not starting the run")
    if bool(args.agent2) != bool(args.cmd2) or (args.agent2 and not args.login) or ("notes" in arms and args.suite != "sessions"):
        sys.exit("--agent2 and --cmd2 go together and need --login; the notes arm is for --suite sessions")
    agent = f"{args.agent}>{args.agent2}" if args.agent2 else args.agent
    pool = [s for s in SCENARIOS if not args.agent2 or s["kind"].startswith("resume")] if args.suite == "sessions" else PAIRS
    wanted = [p for p in pool if not args.pairs or any(p["id"].startswith(x.strip()) for x in args.pairs.split(","))]
    out = Path(args.out) if args.out else RESULTS
    out.parent.mkdir(parents=True, exist_ok=True)
    new = not out.exists()
    if not new and open(out).readline().strip().split(",") != FIELDS:
        sys.exit(f"{out} was written by an older harness (other columns); pass a new --out")
    keep = Path(args.keep_logs) if args.keep_logs else None
    # a stopped run (a usage limit) goes on where it was: whatever already has a valid row is not run again
    done = set() if new else {(r["pair"], r["arm"], int(r["run"])) for r in csv.DictReader(open(out)) if r["agent"] == agent and not r["reason"].startswith("invalid")}
    with open(out, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        # Interleave arms per pair and run, so drift in the model or the network does not land on one arm.
        for r in range(1, args.runs + 1):
            for pair in wanted:
                for arm in (arms if r % 2 else list(reversed(arms))):
                    if (pair["id"], arm, r) in done:
                        continue
                    fixed = Path(args.root) if args.root else None
                    if args.suite == "sessions":
                        row = run_session(pair, arm, r, args.cmd, agent, args.timeout, keep, args.home_file, args.login, fixed, args.cmd2)
                    else:
                        row = run_pair(pair, arm, r, args.cmd, args.agent, args.timeout, keep, args.followup_cmd, args.home_file,
                                       args.login, fixed)
                    w.writerow(row)
                    f.flush()
                    verdict = "INVALID" if row["reason"].startswith("invalid") else ("PASS" if row["passed"] else "FAIL")
                    print(f"{row['pair']:<24} {arm:<10} run {r}: {verdict} {row['reason'][:70]}  tokens={row['tokens']} {row['seconds']}s "
                          f"mcp={row['mcp_calls']} digests={row['digests']}", flush=True)
    return 0


# ── report ────────────────────────────────────────────────────────────────────
def is_conflict(row: dict) -> bool:
    return "merge conflict" in row["reason"]


def report(args) -> int:
    path = Path(args.out) if args.out else RESULTS
    if not path.exists():
        print(f"no results yet ({path})")
        return 0
    all_rows = list(csv.DictReader(open(path)))
    rows = [r for r in all_rows if not r["reason"].startswith("invalid")]
    if len(rows) < len(all_rows):
        print(f"{len(all_rows) - len(rows)} invalid run(s) left out (an agent got no model output)")
    by_arm: dict[str, list[dict]] = {}
    for r in rows:
        by_arm.setdefault(r["arm"], []).append(r)
    arms = [a for a in ARMS if a in by_arm]
    per_pair = {a: {} for a in arms}
    for a in arms:
        for r in by_arm[a]:
            per_pair[a].setdefault(r["pair"], []).append(int(r["passed"]))
    sep = " | " if args.md else "  "
    kinds = sorted({r["kind"] for r in rows})
    head = ["arm", "runs", "joint pass (95% CI)", *kinds, "merge conflicts", "pass when merged (95% CI)",
            "AutoMemory calls/pair", "digests/pair", "tokens/pair", "s/pair"]
    lines = [sep.join(head)]
    if args.md:
        lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for a in arms:
        rs = by_arm[a]
        k, n = sum(int(r["passed"]) for r in rs), len(rs)
        lo, hi = wilson(k, n)

        def kind(kd):
            sub = [int(r["passed"]) for r in rs if r["kind"] == kd]
            return f"{sum(sub)}/{len(sub)}" if sub else "-"

        conflicts = sum(is_conflict(r) for r in rs)
        merged = [int(r["passed"]) for r in rs if not is_conflict(r)]
        mlo, mhi = wilson(sum(merged), len(merged))
        when_merged = f"{sum(merged)}/{len(merged)} ({mlo:.0%}-{mhi:.0%})" if merged else "-"

        def per(col):
            vals = [int(r[col]) for r in rs if (r.get(col) or "") != ""]
            return f"{statistics.mean(vals):.1f}" if vals else "-"

        tok = statistics.median([int(r["tokens"]) for r in rs]) if rs else 0
        sec = statistics.median([float(r["seconds"]) for r in rs]) if rs else 0
        cells = [a, str(n), f"{k / n:.0%} ({lo:.0%}-{hi:.0%})", *[kind(x) for x in kinds], str(conflicts), when_merged, per("mcp_calls"), per("digests"), f"{tok:.0f}", f"{sec:.0f}"]
        lines.append(("| " + " | ".join(cells) + " |") if args.md else sep.join(cells))
    print("\n".join(lines))
    if "off" in arms:
        print("\npaired by pair, against off (mean difference in joint pass rate, 95% bootstrap interval):")
        for a in arms:
            if a == "off":
                continue
            mean, lo, hi, n = paired_delta(per_pair["off"], per_pair[a])
            print(f"  {a:<10} {mean:+.0%} ({lo:+.0%} to {hi:+.0%}) over {n} pairs")
    small = [a for a in arms if len({r['pair'] for r in by_arm[a]}) < 20]
    if small:
        print(f"\nnote: fewer than 20 pairs in {', '.join(small)}; read the intervals, not the point estimates")
    return 0


# ── mechanics (scripted agents, no model) ─────────────────────────────────────
def mechanics(_args) -> int:
    """For each connected arm: A's live MCP session records a decision, B records a different one on the same topic, then each sends a prompt.
    Checks what reaches B and whether A's decision stays in force, so a real run's arms differ only where they should."""
    b = binary()
    bad = 0
    expect = {  # arm: (B's prompt is told A's decision, A's decision still in force after B records, A's prompt is asked about B's)
        "memory": (False, False, False),
        "digest": (True, False, False),
        "ownership": (True, True, True),
    }
    for arm, (b_told, a_holds, a_asked) in expect.items():
        root = Path(tempfile.mkdtemp(prefix=f"ma-mech-{arm}-"))
        try:
            home = root / "home"
            home.mkdir()
            repo = make_repo(root)
            env = setup_arm(arm, home, repo, "claude")
            # the same layout as a real run: each agent in its own worktree of one repository
            wa, wb = root / "wa", root / "wb"
            git(repo, "worktree", "add", "-q", "-b", "a", str(wa))
            git(repo, "worktree", "add", "-q", "-b", "b", str(wb), "main")
            where = {"A": wa, "B": wb}

            def hook(session, event, payload):
                payload = {"session_id": session, "cwd": str(where[session]), **payload}
                r = subprocess.run([b, "hook", "--agent", "claude", "--event", event, "--project", "auto"], input=json.dumps(payload),
                                   capture_output=True, text=True, cwd=where[session], env=env, timeout=30)
                return r.stdout

            prompt = lambda s: hook(s, "prompt", {"hook_event_name": "UserPromptSubmit", "prompt": "go on"})  # noqa: E731
            prompt("A"); prompt("B")
            a = subprocess.Popen([b, "mcp", "--agent", "claude"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=wa, env=env)

            def a_call(i, method, params):
                a.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n"); a.stdin.flush()
                while True:
                    resp = json.loads(a.stdout.readline())
                    if resp.get("id") == i:
                        return resp

            a_call(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "claude", "version": "1"}})
            args = {"topic": "user lookup", "decision": "Rename get_user to find_user", "reason": "clearer"}
            a_call(2, "tools/call", {"name": "decision.record", "arguments": args})
            hook("A", "post-tool", {"hook_event_name": "PostToolUse", "tool_name": "mcp__automemory__decision_record", "tool_input": args, "tool_response": {}})
            told_b = "find_user" in prompt("B")
            mcp_call(b, env, wb, "decision.record", topic="user lookup", decision="Keep get_user", reason="callers", agent="codex")
            got = json.loads(mcp_call(b, env, wb, "decision.get", topic="user lookup"))
            holds = "find_user" in json.dumps(got.get("active"))
            asked = "you hold this topic" in prompt("A")
            a.stdin.close(); a.wait(timeout=10)
            for label, want, have in (("B is told A's decision at its next prompt", b_told, told_b),
                                      ("A's decision stays in force", a_holds, holds),
                                      ("A is asked about B's proposal", a_asked, asked)):
                ok = want == have
                bad += not ok
                print(f"  {'PASS' if ok else 'FAIL'}  {arm:<10} {label}: {'yes' if have else 'no'} (expected {'yes' if want else 'no'})")
        finally:
            shutil.rmtree(root, ignore_errors=True)
    print(f"mechanics: {'OK' if not bad else str(bad) + ' FAILED'}")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd_name", required=True)
    sub.add_parser("selftest")
    sub.add_parser("mechanics")
    r = sub.add_parser("run")
    r.add_argument("--cmd", required=True, help="agent command; {prompt} and {workdir} are filled in")
    r.add_argument("--agent", default="claude", help="what `automemory connect` sets up (claude, codex, agy)")
    r.add_argument("--agent2", default="", help="sessions suite: the agent session 2 runs on (a hand-off between vendors)")
    r.add_argument("--cmd2", default="", help="its command")
    r.add_argument("--arms", default="off,memory,digest,ownership")
    r.add_argument("--runs", type=int, default=3)
    r.add_argument("--pairs", default="", help="comma-separated id prefixes (default: all)")
    r.add_argument("--timeout", type=int, default=900, help="seconds per agent")
    r.add_argument("--keep-logs", default="", help="copy agent output, transcripts and usage.json here")
    r.add_argument("--home-file", action="append", default=[], help="DEST=SRC: copy SRC to DEST under each throwaway HOME "
                   "(agy: .gemini/antigravity-cli/settings.json=<file with {\"modelProvider\": \"gemini\"}>)")
    r.add_argument("--followup-cmd", default="", help="round 2: resume each session with a second prompt; {session} is its id "
                   "(claude: 'claude -p {prompt} --resume {session} ...'; gemini resumes by index, so: 'gemini -p {prompt} --resume latest ...')")
    r.add_argument("--login", action="store_true", help="agents keep your HOME and their own sign-in; AutoMemory runs in a throwaway "
                   "home and is connected per project (see the top of this file)")
    r.add_argument("--root", default="", help="run every pair in this folder (wiped before each run), e.g. one Codex trusts")
    r.add_argument("--suite", default="pairs", choices=("pairs", "sessions"), help="pairs: two agents at once on related tasks; sessions: "
                   "work carried into a new session (resume-cold, resume-warm) and one agent knowing what another does (aware)")
    r.add_argument("--out", default="", help="results file (default results/multi_agent.csv)")
    rp = sub.add_parser("report")
    rp.add_argument("--md", action="store_true")
    rp.add_argument("--out", default="", help="results file to read")
    a = ap.parse_args()
    return {"selftest": selftest, "mechanics": mechanics, "run": run, "report": report}[a.cmd_name](a)


if __name__ == "__main__":
    sys.exit(main())
