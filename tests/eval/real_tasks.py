#!/usr/bin/env python3
"""Real tasks for the eval: hard, under-specified fixes taken from this repository's own history.

Each task is `tests/eval/real/<id>.json` plus a hidden test `<id>.hidden.py`. The agent never sees the hidden test: it is run from
here against the binary built in the agent's worktree, through the scenario harness (`tests/lib/harness.py`) in a throwaway HOME
with keys in a file, never the keychain.

A task from another repository names it in `repo` (a path; `~` is expanded) and has `verify`, a command run in the worktree, instead of a
Python hidden test: its hidden test files live in `<id>.hidden/` at their paths in that repository and are copied in before `verify` runs.

Two sources of a task's starting point:
  historical  base = the commit before the fix (`base`), the fix is `fix`
  reverted    base = `fix` with `<id>.revert.patch` applied (the fix and its tests taken out of a commit that bundled several)

    python3 tests/eval/real_tasks.py list
    python3 tests/eval/real_tasks.py check [ids...]     # the gate: every hidden test fails on the base and passes on the fix
    python3 tests/eval/real_tasks.py prepare <id> <dir> # a worktree at the task's base (what an agent starts from)
    python3 tests/eval/real_tasks.py score <id> <dir>   # build <dir> and run the hidden test (exit 0 = pass)

Task fields: id, kind (vague | long | stale), split (dev | heldout), source (historical | reverted), base, fix, title,
knowledge (what an earlier session was told), sessions (the earlier sessions' prompts, in order), prompt (the vague request),
hints (three, from least to most telling), crate (for the regression run), notes.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TASKS = Path(__file__).resolve().parent / "real"
LIB = REPO / "tests" / "lib"
# the repository's own target folder: macOS clears the temp folder now and then, which left a cached build missing a generated file
TARGET = Path(os.environ.get("REAL_TASKS_TARGET", REPO / "target" / "real-tasks"))
KINDS = {"vague", "long", "stale"}
FIELDS = ["id", "kind", "split", "source", "base", "fix", "title", "knowledge", "sessions", "prompt", "hints", "crate", "notes"]


def load(ids=None):
    out = []
    for p in sorted(TASKS.glob("*.json")):
        t = json.loads(p.read_text())
        if ids and t["id"] not in ids:
            continue
        missing = [f for f in FIELDS if f not in t]
        assert not missing, f"{p.name}: missing {missing}"
        assert t["id"] == p.stem, f"{p.name}: id {t['id']} does not match the file name"
        assert t["kind"] in KINDS and t["split"] in ("dev", "heldout") and t["source"] in ("historical", "reverted"), p.name
        assert len(t["hints"]) == 3 and t["sessions"], f"{p.name}: three hints and at least one earlier session"
        if t.get("verify"):
            assert (TASKS / f"{t['id']}.hidden").is_dir(), f"{p.name}: no hidden test files"
        else:
            assert (TASKS / f"{t['id']}.hidden.py").is_file(), f"{p.name}: no hidden test"
        if t["source"] == "reverted":
            assert (TASKS / f"{t['id']}.revert.patch").is_file(), f"{p.name}: no revert patch"
        out.append(t)
    return out


def sh(*args, cwd=None, check=True, env=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, args))}\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
    return r


def repo_of(t):
    return Path(os.path.expanduser(t["repo"])) if t.get("repo") else REPO


def worktree(commit, dest, repo=REPO):
    dest = Path(dest)
    if dest.exists():
        sh("git", "worktree", "remove", "--force", str(dest), cwd=repo, check=False)
        shutil.rmtree(dest, ignore_errors=True)
    sh("git", "worktree", "add", "--detach", "-q", str(dest), commit, cwd=repo)
    return dest


def prepare(t, dest, at="base"):
    """A worktree at the task's base (at="base") or at its fix (at="fix")."""
    repo = repo_of(t)
    if at == "fix":
        return worktree(t["fix"], dest, repo)
    if t["source"] == "historical":
        return worktree(t["base"], dest, repo)
    d = worktree(t["fix"], dest, repo)
    sh("git", "apply", str(TASKS / f"{t['id']}.revert.patch"), cwd=d)
    # The system git, on purpose: this worktree is a throwaway copy, and a Tracewise git shim on PATH refuses commits while the project has changes without a reason.
    sh("/usr/bin/git" if os.path.exists("/usr/bin/git") else "git", "-c", "user.name=eval", "-c", "user.email=eval@local", "commit", "-qam", f"base for {t['id']}", cwd=d)
    return d


BUILD_LOCK = threading.Lock()  # runs in parallel (real_run --jobs) share TARGET: build and copy the binary out under one hold


def build(d):
    env = {**os.environ, "CARGO_TARGET_DIR": str(TARGET)}
    with BUILD_LOCK:
        # Another run's build of another tree may be newer than this tree's edits, and cargo, going by file times, would reuse it.
        for f in (Path(d) / "crates").rglob("*.rs"):
            os.utime(f)
        r = sh("cargo", "build", "-q", "-p", "automemory", cwd=d, check=False, env=env)
        if r.returncode != 0:
            return None, (r.stderr or r.stdout)[-1500:]
        exe = TARGET / "debug" / "automemory"
        # Builds of different commits share the target folder; keep this one's binary apart.
        keep = Path(tempfile.mkdtemp(prefix="am-real-bin-")) / "automemory"
        shutil.copy2(exe, keep)
    return keep, ""


def hidden(t, exe):
    env = {**os.environ, "AUTOMEMORY_BIN": str(exe), "AUTOMEMORY_SECRETS_BACKEND": "file", "PYTHONPATH": str(LIB)}
    env.pop("AUTOMEMORY_KEY", None)
    r = subprocess.run([sys.executable, str(TASKS / f"{t['id']}.hidden.py")], capture_output=True, text=True, env=env, timeout=600)
    return r.returncode == 0, (r.stdout + r.stderr)[-1200:]


def verify_files(t, d):
    """Another repository's task: copy the hidden test files in, run `verify` there."""
    src = TASKS / f"{t['id']}.hidden"
    for f in src.rglob("*"):
        if f.is_file():
            dest = Path(d) / f.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
    env = {**os.environ, "CARGO_TARGET_DIR": str(TARGET.with_name(TARGET.name + "-" + repo_of(t).name))}
    r = subprocess.run(t["verify"], shell=True, cwd=d, capture_output=True, text=True, env=env, timeout=1800)
    return r.returncode == 0, (r.stdout + r.stderr)[-1200:]


def score(t, d):
    if t.get("verify"):
        return verify_files(t, d)
    exe, err = build(d)
    if not exe:
        return False, "build failed: " + err
    try:
        return hidden(t, exe)
    finally:
        shutil.rmtree(exe.parent, ignore_errors=True)


def check(tasks):
    bad = 0
    for t in tasks:
        line = []
        for at, want in (("base", False), ("fix", True)):
            d = Path(tempfile.mkdtemp(prefix=f"am-real-{t['id']}-{at}-"))
            try:
                prepare(t, d, at)
                ok, out = score(t, d)
            except Exception as e:  # noqa: BLE001
                ok, out = None, str(e)
            finally:
                sh("git", "worktree", "remove", "--force", str(d), cwd=repo_of(t), check=False)
                shutil.rmtree(d, ignore_errors=True)
            good = ok is want
            bad += not good
            line.append(f"{at}={'pass' if ok else 'FAIL' if ok is False else 'ERROR'}{'' if good else ' (wrong)'}")
            if not good:
                print(f"--- {t['id']} at {at}:\n{out}\n---")
        print(f"{'OK ' if 'wrong' not in ' '.join(line) else 'BAD'} {t['id']:32} {t['kind']:6} {t['split']:8} {'  '.join(line)}", flush=True)
    print(f"\n{len(tasks)} task(s), {bad} wrong result(s)")
    return bad == 0


def main():
    cmd, *args = sys.argv[1:] or ["list"]
    if cmd == "list":
        tasks = load()
        for t in tasks:
            print(f"{t['id']:32} {t['kind']:6} {t['split']:8} {t['source']:10} {t['title']}")
        by = lambda k: {v: sum(1 for t in tasks if t[k] == v) for v in sorted({t[k] for t in tasks})}  # noqa: E731
        print(f"\n{len(tasks)} tasks; kind {by('kind')}; split {by('split')}; source {by('source')}")
    elif cmd == "check":
        sys.exit(0 if check(load(args or None)) else 1)
    elif cmd == "prepare":
        print(prepare(load([args[0]])[0], Path(args[1])))
    elif cmd == "score":
        ok, out = score(load([args[0]])[0], Path(args[1]))
        print(out)
        sys.exit(0 if ok else 1)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
