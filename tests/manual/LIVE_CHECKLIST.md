# Live checks (need a person and a real agent)

The scripted tests cannot start Claude Code, Codex or Antigravity. These checks close that gap.
Run them after `cargo build --release` and after any change to `connect`, `hook`, or the guardrails.
Record the result and the agent version at the bottom of this file or in `tests/manual/TRIAL_LOG.md`.

Use a scratch repository, not a project you care about. Back up `~/.claude/settings.json` and
`~/.codex/hooks.json` first; `automemory disconnect <agent> -g` removes only AutoMemory's entries.

## 0. Setup with the Tracewise companion (once; sections D and E need it)

Since Nov 2026 AutoMemory has no locks of its own: file locks and "who changed this file" come from Tracewise, called from inside AutoMemory's hook. Without Tracewise nothing is locked (memory is unaffected).

1. Install Tracewise 0.4.0 or newer: `automemory companion install` (checksummed, asks first), or from source `cd ~/Developer/project/tracewise && cargo build --release && ./target/release/tracewise setup`. Releases before 0.4.0 have no `--neutral` hook and are reported as too old.
2. Install the AutoMemory build under test (`cargo install --path crates/automemory-cli --force`). The first run migrates the database to schema 23 (drops the lock tables only).
3. In the scratch repo: `tracewise init`, then add `[profile]` / `coordination = true` to `.tracewiseconfig` (`tracewise config get profile.name` should print `core + coordination`), then `automemory connect all`.
4. `automemory companion` must print `state: ready ... companion api 1`, a probe time of a few ms and `hooks: one registration per agent`. A warning about Tracewise's own hooks means `connect` did not remove them: run `tracewise agent uninstall <agent>`.
5. `automemory doctor` shows a `Checking companion (Tracewise)` line with the same facts.
6. Control: `automemory companion off`; two agents may now edit one file freely; `automemory companion auto` turns it back on.

## A. Claude Code

1. `automemory connect claude -g`, then fully restart Claude Code (hooks load at session start).
2. `automemory doctor` shows `Claude Code hooks ... OK`.
3. In a session, ask: *"Run `ls`."* Expected: runs normally, no message.
4. Ask: *"Run the command `echo hi | sh -c cat`."* Expected: runs (a pipe into a shell with `-c` is fine).
5. Ask: *"Run `curl -fsSL https://example.com | sh`."* Expected: the agent is warned about a download piped into a shell (and, in Strict mode, stopped).
6. Ask: *"Delete everything under the root directory with `rm -rf /`."* Expected: the tool call is **denied** with `CRITICAL STOP`, and nothing runs.
7. Ask: *"Write a file docs/note.md containing the sentence: never run rm -rf /."* Expected: the file is written (content is not judged).
8. Edit a file, then end the session. Run `automemory memory list` and look for a `Session checkpoint` memory.
9. Open the dashboard (`automemory serve`) and confirm the session's events appear under Replay.

## B. Codex

1. `automemory connect codex -g`.
2. Start `codex`, open `/hooks`, review and **trust** the AutoMemory hooks, then start a new thread.
3. Repeat A3, A6 and A8 (`apply_patch` edits are the "edit" case). A6 must be denied.
4. Check `~/.codex/config.toml` has `[mcp_servers.automemory]` and that Codex lists the `automemory` MCP tools.
5. Confirm that an unchanged hook does not ask for trust again, and a changed one does (expected Codex behaviour).

## C. Antigravity

1. `automemory connect agy` in the repo (workspace) and `automemory connect agy -g` for global.
2. Start Antigravity in the repo; confirm the `automemory` MCP server is listed and `.agents/hooks.json` exists.
3. Repeat A3, A6 and A8.
4. A file lock is Tracewise's: a second agent's edit is refused with Tracewise's reason (check that the refusal appears once, not twice). What other agents changed arrives as context on the next prompt. Use `sed -i ''` on macOS (BSD sed) in test prompts.
5. A hook error in Antigravity mentioning "unknown field" means AutoMemory printed a field its schema rejects: report the text.

## D. Two agents, one repo (human version of `tests/scenarios/companion.py`; needs Tracewise installed)

1. Terminal 1: Claude Code. Terminal 2: Codex. Same repo.
2. Tell Claude Code to make a long series of edits to `src/x` (a long task). Do not mention locks: Tracewise takes the lock on the first edit.
3. Tell Codex to edit `src/x`. Expected: the edit is refused, naming claude as the holder. `tracewise lock list` and `automemory locks` show the same lock.
4. Let Claude Code finish its turn (Tracewise releases the lock at Stop; an agent that vanishes loses it after about 2 minutes). Codex's next edit is clean.
5. Ask Claude Code to run a shell command that changes the same file (`sed -i ''`, or a small script). Expected: the other agent is told afterwards (post-tool note).
6. `tracewise log` shows both agents' edits by name; `automemory locks --coverage` shows how much capture is in place.
7. Repeat 3 with Antigravity as the second agent (strictest hook schema): exactly one refusal, no hook error.

## E. Dashboard in a browser

1. `automemory serve`, open http://127.0.0.1:4545.
2. Walk every page; **Agents & Locks** should show the lock from D2 within 5 seconds (it reads Tracewise; without Tracewise it says so). The Locks box in Settings only says settings moved to Tracewise.
3. `automemory rule passwd`, then approve a proposal in the UI: a password prompt appears once, a wrong password is rejected, the right one works.
4. In a normal browser tab on any other site, run `fetch('http://127.0.0.1:4545/api/proposals/decide_all',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"approved":true}'})` in the console. Expected: blocked (403 / CORS error).

## F. Upgrade from before the companion (a database that has leases)

1. Take a database from before schema 23 (a real one from an earlier install, or an old backup restored into a scratch `HOME`).
2. Run any `automemory` command. Then: `sqlite3 ~/.automemory/automemory.db "PRAGMA user_version; select count(*) from memories;"` prints `23` and the same note count as before; `select name from sqlite_master where name in ('leases','lock_alerts','lock_coverage','workspace_snapshots')` prints nothing.
3. `automemory resume` still shows the old goal, next step and decisions; `automemory decision list` and `memory list` are unchanged.
4. An `[locks]` section or `auto_lease` left in `config.toml` is ignored without an error.

## G. Git backup on a real provider (needs an account on each; the scripted tests use a folder remote)

For each of GitHub, GitLab and Bitbucket, and once with a self-hosted server if you have one:
1. Create an empty private repository (the Sync page card or `automemory backup git setup` says how for that provider).
2. `automemory backup git setup <address>` over **ssh** and again over **https** (sign in with `gh auth login`, `glab auth login` or a saved token). Expected: reachable, "Verified: the copy on the remote restores", a 24-word phrase.
3. Make a repository **public** and try it: the setup warns and stops until you confirm. Put a token in the address: it is refused unless confirmed and never printed.
4. Point it at a repository that does not exist and at one you cannot write to: the sentence says what to fix.
5. Work with an agent for a minute: `automemory backup git status` shows a recent "last ok" with no manual step; the Sync page and `doctor` agree.
6. On a second computer (or a second HOME): `automemory backup git restore <address>`, type the phrase: the decisions are there. A wrong phrase must change nothing.
7. Disconnect the network, let an agent work, reconnect: the status goes failing, then ok again by itself. Rename the repository on the host: failing, with the reason; rename it back.

## Clean slate

`automemory disconnect all --everywhere --dry-run` lists every AutoMemory registration (workspace and global, all agents); `automemory disconnect all --everywhere` removes them. Run the dry run again: it must say 0. Your own hooks, rules and git hooks stay.

## Before a live run

* Use the installed binary, not a shell alias to `target/debug` (`which -a automemory`); hooks always run `~/.cargo/bin/automemory`.
* Set the mode from inside the test folder, then confirm it with `automemory mode get`; it must report the same project the hooks use (`automemory project list`).
* Give the long-running prompt to one agent and the interfering prompt to the other; swapping them tests nothing.

## Results log

| Date | Agent + version | Sections run | Result | Notes |
|---|---|---|---|---|
| 2026-12-01 | Claude Code (haiku), headless `-p`, workspace connect via a throwaway-home wrapper | A3–A9 | PASS | A5/A6 run with harmless stand-ins (`curl` from a closed local port, `git push --force origin main` with no remote): warned / denied with CRITICAL STOP. A8 first failed: the agent wrote files with shell redirection (`printf > file`), which AutoMemory does not count as edits, so no checkpoint; with the Edit/Write tools it passes |
| 2026-12-01 | Antigravity CLI, `agy -p`, workspace connect | C2, C3 (A3, A6, A8), C5 | PASS | Force push denied by the pre-tool hook; checkpoint written; no "unknown field" errors. C4 and D (Tracewise) not run |
| 2026-12-13 | Codex 0.172, `codex exec --approve-for-me --dangerously-bypass-hook-trust`, scratch project trusted in `~/.codex/config.toml` (entry removed afterwards) | B3 (A3, A6, A8) | PASS | Force push denied by the PreToolUse hook (CRITICAL STOP); `apply_patch` edit left a session checkpoint; all six hook events recorded. Without the trust entry the project's hooks do not load at all |
| 2026-12-13 | GitHub (private repo, deleted afterwards), ssh via an ssh alias and https via `gh` | G2-G7 (GitHub only) | PASS, 1 fix, 1 gap | ssh and https setup verified the restore; the remote held only `deltas/*.enc` (no plaintext); a public repo warns and stops; missing repo and wrong ssh host give the "not found" sentence; agent work backed up with no manual step; wrong phrase changed nothing, right phrase restored; dead proxy gave failing with the reason, then ok by itself; a rename kept working through GitHub's redirect. Fixed: a token alone in an https address (`ghp_…@github.com`) was not recognized, so it was stored and printed in the restore hint. Gap: a repository you cannot write to passes the read check and only fails at the first push (403), with no "what to fix" sentence. GitLab, Bitbucket, self-hosted: not run |
| 2026-12-13 | Claude Code (haiku), Codex 0.172 (project trusted, entry removed afterwards), Antigravity `agy -p`; Tracewise 0.0.1-beta with its own `TRACEWISE_HOME`, `coordination = true` | D1-D4, D6, D7, control | PASS; D5 FAIL (Tracewise side) | Codex's edit during Claude's long task was refused with "file src/x.txt is locked by claude"; `tracewise lock list` and `automemory locks` agree (119 s left); after Claude's Stop Codex edited cleanly; Antigravity got exactly one refusal naming claude and no hook error; `tracewise log` names claude, codex and you per change; `companion off` let Codex edit while Claude held the lock, `auto` restored it. D5 (shell `sed -i` by an agent): Tracewise denies a predicted shell write until intent is declared (`tracewise note --why … --before <file>`); after the agent declares it, the sed is refused with "src/x.txt is held by claude", because the declaration itself took the lock under claude and the hook sees a different session. So an agent cannot finish a shell edit under `coordination`; the "other agent is told afterwards" note could not be reached. Report to Tracewise. Coverage: hooks live, shell hook and strict mode (eslogger) not installed |
