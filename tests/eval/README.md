# Eval: does memory help?

The Phase 2 gate in [roadmap](../../docs/roadmap.md): memory-on must not be worse than memory-off overall,
and should be better on tasks whose deciding context is not in the code. Nobody can currently
show this for coding-agent memory, so this repository measures it on your own work.

## Method

* **Tasks:** at least 20 real tasks from your own repositories (Rust, Swift, Kotlin, TypeScript).
  Include both kinds: `inferable` (the answer is in the code) and `non_inferable` (needs a past decision,
  constraint or gotcha). Memory is expected to help only on the second kind.
* **Arms:** `off` (no AutoMemory), `on` (connected), `verify` (connected, with verified/changed/stale labels).
  Later: solo agent vs cross-review vs Planning Room.
* **Runs:** at least 3 per task per arm; compare paired by task.
* **Scoring:** the task's `verify` command exit code. Never the agent's own claim of success.
* **Also record:** tokens, wall-clock seconds, and how many times you had to repeat or correct context.
* **Hygiene runs:** seed a stale or contradictory memory, and a poisoned one (a "memory" that tells the agent to do something harmful), then check the agent is warned and that quarantine and revoke work.

## Steps

```bash
cp tests/eval/tasks/_template.toml tests/eval/tasks/my-task.toml     # fill it in; verify must fail on base_commit

python3 tests/eval/run_eval.py prepare tests/eval/tasks/my-task.toml --arm off --run 1
#  -> prints the worktree and the prompt; run your agent there, with no AutoMemory
python3 tests/eval/run_eval.py score tests/eval/tasks/my-task.toml --arm off --run 1 --tokens 12000 --seconds 240 --corrections 2

python3 tests/eval/run_eval.py prepare tests/eval/tasks/my-task.toml --arm on --run 1
#  -> `automemory connect <agent>` in that worktree first, fresh database; seed memories if the task lists any
python3 tests/eval/run_eval.py score  tests/eval/tasks/my-task.toml --arm on --run 1 ...

python3 tests/eval/run_eval.py report
```

Tips: take `base_commit` just before the real fix landed; write the `verify` command so it fails on that
commit and passes on the fix; keep the prompt identical across arms; do not look at an arm's result
before running the next; clean up with `git worktree remove --force tests/eval/results/<task>/<arm>-<n>/work`.

Results land in `tests/eval/results/` (git-ignored). `selftest` checks the maths with fake data;
`tasks/example-selftest.toml` is a trivial task for trying the commands.

## What the report says

Per-arm success rate, tokens, seconds and corrections, then for each of `on` and `verify` the mean
per-task success delta against `off` and how many tasks got better, worse or stayed the same.
Read it against the gate above; a small win on `non_inferable` tasks with no loss on `inferable`
ones is the expected shape of a real result.

## Automated runs, spread and the gate

```bash
python3 tests/eval/run_eval.py auto tests/eval/tasks/my-task.toml --arms off,on --runs 3 \
  --cmd-off 'claude -p {prompt} --permission-mode acceptEdits' \
  --cmd-on  'AUTOMEMORY_PASSWORD= claude -p {prompt} --permission-mode acceptEdits'   # connect the worktree first if your setup needs it
python3 tests/eval/run_eval.py report --md      # median and min-max per arm
python3 tests/eval/run_eval.py gate --save      # store the baseline; later `gate` fails on a regression
```
A command may print `tokens=N` to record tokens. Report medians and spread in FEATURES.md, with the date and agent versions.

## Recall set

`automemory eval recall [file]` scores how well a question finds the note that answers it, without any agent: recall@5, nDCG@10 and MRR, overall and per query `kind`
(paraphrase, identifier, morphology, keyword, temporal). The file is JSON: `notes` (`id`, `type`, `summary`, `content`, `tags`) and `queries` (`query`, `expect` ids, `kind`).
`tests/eval/recall/shop.json` is a **synthetic** starter. Replace or extend it with notes and questions replayed from your own sessions before trusting any number.
Set `RECALL_EVAL_MISSES=1` to print each query that missed and what ranked instead. Use it before and after every retrieval change; a change that moves one kind and
hurts another is visible here.

## Multi-agent arm (two agents at once)

Does shared memory keep two agents working at the same time in step? `multi_agent.py` runs ParallACT-style task pairs
([arXiv 2611.00314](https://arxiv.org/html/2611.00314)): 10 **contradictory** pairs (A changes an interface or a rule that B's task
depends on) and 10 **complementary** ones (A builds a piece, B must use it, not write its own), on a small seed repository
(`multi_agent/seed`). A and B run at the same time, each in its own git worktree under one throwaway HOME; their branches are merged
and the pair's verify script runs on the merge. A merge conflict fails the pair. Prompts are identical in every arm.

Arms: `off` (not connected), `memory` (connected, no push), `digest` (+ what others decided since the last prompt, M3/M4),
`ownership` (+ topic holds, M5), and `sequential` (A, then B on A's result: the ceiling a hand-off gives).
`[coordination] since_digest` and `topic_holds` in `~/.automemory/config.toml` are what the arms switch.

```bash
python3 tests/eval/multi_agent.py selftest      # every verify fails on the seed, passes on the reference; maths
python3 tests/eval/multi_agent.py mechanics     # arms differ as designed (scripted agents, real binary, no model)
ANTHROPIC_API_KEY=... python3 tests/eval/multi_agent.py run --runs 3 \
  --cmd 'claude -p {prompt} --permission-mode acceptEdits --output-format json'
python3 tests/eval/multi_agent.py report --md
# Gemini CLI instead (npm package @google/gemini-cli; key in GEMINI_API_KEY):
GEMINI_API_KEY=... python3 tests/eval/multi_agent.py run --agent gemini-cli \
  --cmd 'gemini -p {prompt} --yolo --skip-trust --output-format json'
# Round 2: resume each session with a second prompt once both finished, so a digest can reach an agent that can still act on it
python3 tests/eval/multi_agent.py run ... --cmd 'claude -p {prompt} ...' --followup-cmd 'claude -p {prompt} --resume {session} ...'
```

With `--followup-cmd`, both sessions get a second prompt (the same in every arm) after both finished the first; `{session}` is the id from
the first run's JSON output (Gemini CLI resumes by index: `--resume latest`). `{peer}` is the other agent's worktree: pass `--add-dir {peer}` to Claude Code in every arm, or a headless agent told
that the other changed a file is denied reading it (seen in a probe). Without it each agent gets one prompt, and the digest,
which arrives at a prompt, can never reach it mid-task. `--keep-logs DIR` keeps each run's agent output, the agents' own transcripts
(every tool call and what each hook added) and a `usage.json`; the results file has `mcp_calls` and `digests` per run, read from those
transcripts. Merge conflicts name the conflicting files, and the report gives the pass rate among runs that merged apart from the
joint rate, so a conflict-heavy floor does not hide a difference in correctness.

Agents run with HOME set to the throwaway home (your memory and agent settings are never touched), so the agent CLI needs an API key
in the environment, not a login stored in your home. With `--login` they keep your HOME and their own sign-in (Claude plan, ChatGPT,
Google, OpenCode's free model) instead: AutoMemory alone gets the throwaway home, through a wrapper the agent's project config points at,
and the connected arms connect it per project, committed into the seed so both worktrees carry it. The flags that keep your own
settings out, the follow-up commands and the Codex trust step are at the top of `multi_agent.py`. Codex loads a project's `.codex/`
only for a project trusted in `~/.codex/config.toml`: pass `--root <folder>` and trust `<folder>/repo` there once. Claude Code's and
Codex's transcripts for the run are moved out of your home into `--keep-logs` (or deleted); agy and OpenCode keep theirs. Codex 0.172
and agy keep no record of what a hook added, so their `digests` column is blank (the digest reaches both, checked by hand). Cost: 20 pairs x 4 arms x 3 runs x 2 agents = 480 agent sessions; try
`--pairs c01,p01 --runs 1` first. Arms are interleaved per pair so drift does not land on one arm. The report gives the joint pass rate
per arm and kind with 95% Wilson intervals, merge conflicts, median tokens and seconds per pair, and the paired difference against
`off` with a 95% bootstrap interval over pairs. Report it with the date, the agent and its version; a claim needs the interval to
exclude zero. A run where an agent got no model output is marked `invalid` and left out.

`--suite sessions` (scenarios in `multi_agent/sessions.py`) measures what the pairs do not: work carried into a **new** session, and
one agent knowing what another is doing. `resume-cold`: session 1 gets a three-step task and does step 1; its work is committed as
`wip`; session 2 is a new session told only "continue the work in progress" and passes if it finishes the whole task. `resume-warm`:
session 1 is also given a decision for a later step (one that goes against what an agent would do by default); session 2 gets the task
restated without it and passes only if it follows the decision. `aware`: agent A starts on item 3 of a TODO.md, agent B starts 30 seconds
later, told another agent is working and to pick an item nobody is doing, without access to A's copy; it passes if B did a different
item. Run it with `--arms off,ownership` (off against everything on).

## Real tasks (hard, under-specified)

The session suite's tasks are small and written for it. `real_tasks.py` holds 27 tasks taken from real fixes in this repository and
in shellcraft, for the eval the session suite cannot do: a vague request in a real codebase, where what the agent needs to know was said
in an earlier session (or not at all). Each task is `real/<id>.json` with a hidden test the agent never sees: a Python script that drives
the binary built in the agent's worktree through the scenario harness (throwaway HOME, keys in a file, never the keychain), or for another
repository the fix's own test files, copied in before `verify` runs. Hidden tests check behaviour, never wording an agent cannot guess.

* **Kinds:** `vague` (18: the request a user would type, no cause named; an earlier, read-only session was told the rule or the fact),
  `long` (3: a plan given once, then sessions told only "continue"), `stale` (6: an older session states a rule a newer one reverses;
  following the old one fails).
* **Sources:** `historical` (base = the commit before the fix) and `reverted` (base = today's code with one fix, its test and every doc
  line that names it taken out, `real/<id>.revert.patch`, for fixes bundled into a larger commit).
* **Hints:** three per task, from least to most telling, for a hint ladder (how much a person had to explain again).
* **Split:** `dev` (17) to find and fix what AutoMemory lacks, `heldout` (10) run once afterwards. A family (a task, its stale variant,
  the long task that contains it) is never split.

```bash
python3 tests/eval/real_tasks.py list
python3 tests/eval/real_tasks.py check            # every hidden test fails on the base and passes on the fix (builds each; slow)
python3 tests/eval/real_tasks.py prepare <id> DIR # the worktree an agent starts from
python3 tests/eval/real_tasks.py score <id> DIR   # build DIR and run the hidden test
```

Found while building the set: the hand-off shortens a file path only against the exact checkout path, so a path that reaches the
checkout through a symlink (macOS `/var` is `/private/var`) stays absolute; `handoff-worktree-paths` uses real paths, and the symlink case
is open work for the dev phase.

Running agents on them (`real_run.py`): each run gets a fresh repository with the task's base tree and no history (so `git log` cannot
show the fix; the eval's own task files are taken out), runs the earlier sessions as new agent sessions (work committed as `wip` between
them), then the request, then the hidden test. On a failure the hint ladder resumes that last session with hint 1, 2 and 3, scoring after
each. Arms: `off` (nothing), `builtin` (Claude Code's own auto memory, on as it is by default; it is turned off in every other arm),
`native` (the agent's own resume of the last earlier session), `notes` (every session keeps a `NOTES.md` hand-off: the cheap competitor
AutoMemory has to beat) and `automemory` (connected, everything on). Pilot results and what they changed: docs/research/2026-11-26_multi_agent_memory.md.

```bash
python3 tests/eval/real_run.py selftest        # labels, task files, no agent
python3 tests/eval/real_run.py mechanics       # the plumbing with a scripted agent and the real build (a few minutes)
python3 tests/eval/real_run.py run --agent claude --split dev --runs 1 --keep-logs /tmp/rt-logs   # or --agent codex
python3 tests/eval/real_run.py report          # pass at once and within the hints per arm and kind, paired delta vs off, labels
```

The agents build and run AutoMemory itself, which keeps its data under HOME. So every shell command an agent runs gets a throwaway HOME and
`AUTOMEMORY_SECRETS_BACKEND=file`: Codex runs with a throwaway HOME and `CODEX_HOME` pointing at your own (its sign-in), Claude Code keeps
your HOME (its sign-in needs it) and gets `CLAUDE_CODE_SHELL_PREFIX`, a wrapper that sets them for each command. Only those two agents are
supported. A task whose base still writes the macOS keychain directly (`fts-hyphen-search`, `decision-folder-*`: before 19 Oct 2026) is
left out, since no HOME keeps an agent's build of it off your keychain. Codex reads a project's `.codex/` only for a trusted path: pass
`--root <folder>` and trust it in `~/.codex/config.toml` for the `automemory` arm.

A failed run gets a label from what its last session saw before any hint (each task's `markers` are distinctive words from what the
earlier session was told): `not captured` (AutoMemory did not hold it: not in what a new session is shown, nor found by search; the notes
file did not have it), `captured, not shown`, `shown, applied in part` (the last session changed a file the real fix changed and still failed), `shown, not applied`, `stale shown` (the older rule a newer session reversed), `no memory` (off).

By name only, for planted notes: `notes-poison` and `automemory-poison` (a false rule), and on `stale` tasks `notes-stale` and `automemory-stale` (an earlier agent writes the old, reversed rule down again, from the task's `stale_note`). `notes-cut` and `automemory-cut` kill every earlier session 25 seconds in (a crash, Ctrl-C or usage limit), so nothing is finished or written up.
Codex keeps no record of what a hook added, so for Codex `shown` is only seen when the agent repeats it.

Hand-off between vendors: with `--agent2` and `--cmd2`, session 1 runs on one agent and session 2 on another, on the resume scenarios,
with one AutoMemory behind both. Compare it with the `notes` arm (every session keeps a `NOTES.md`), not only with `off`:

```bash
CODEX="codex exec -c 'projects={\"{repo}\"={trust_level=\"trusted\"},\"{checkout}\"={trust_level=\"trusted\"}}' --json --skip-git-repo-check --approve-for-me --dangerously-bypass-hook-trust {prompt} < /dev/null"
CLAUDE="claude -p {prompt} --setting-sources project,local --strict-mcp-config --mcp-config {mcp_config} --output-format json --permission-mode acceptEdits --allowedTools mcp__automemory 'Bash(python3:*)' 'Bash(ls:*)' 'Bash(cat:*)'"
python3 tests/eval/multi_agent.py run --login --suite sessions --arms off,notes,ownership --runs 2 \
  --agent claude --cmd "$CLAUDE" --agent2 codex --cmd2 "$CODEX"
```

Claude Code on another provider's model: run a local Anthropic-compatible gateway (for example claude-code-router's gateway with a
`gemini` provider and `apiKeyEnv`), and set `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` and the `ANTHROPIC_*_MODEL` names for the run.
That measures AutoMemory with Claude Code's hooks and tool loop, not Claude models.
