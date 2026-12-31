# Changelog

What has shipped, by area. Dates are in `git log`. Open work: [docs/roadmap.md](docs/roadmap.md).

## Memory quality plan, step 1 (recall eval)

### Added
- Reasons travel with the hand-off: when Tracewise is installed, the checkpoint each Stop leaves carries why the session changed its files (at most five, secrets removed, automatic reasons left out), and the next session of any agent is told, marked as that session's own words. Never copied into `CLAUDE.local.md`. A recalled note whose files changed now says who changed them last, and why.
- `automemory doctor` and `connect codex` say when Codex does not trust the folder: it then skips the project's hooks and MCP without a word.
- Multi-agent eval: hand-offs between vendors (`--agent claude --agent2 codex --cmd2 ...`, resume scenarios) and a `notes` arm for the session suite. A connected Codex run whose project was not trusted is marked invalid.
- After each Stop, Claude Code projects get a "Where we left off" block in `CLAUDE.local.md` (the plan in the user's words, the last session, what a person recorded), so the next session starts informed even when its hooks do not run. The file is kept out of git (`.git/info/exclude`), your own text in it is kept, and `automemory disconnect` removes the block.
- A session that edited files and left no status or next step on the brief is asked once, at Stop, to leave its hand-off with `continuity.brief` (what is done, what is left, any rule still in force). Turn it off with `AUTOMEMORY_HANDOFF_NUDGE=0`.
- `memory.recall` says what the code says about the files a note cites: `code_check` is `missing` (the file is gone), `changed` (committed to after the note, or uncommitted edits) or `unchanged`, with a detail line. "Unchanged" only means the cited files are as they were; it is never called verified. It runs git for up to five files per note, so it is on recall and not on every hook.

### Changed
- AutoMemory costs fewer tokens. The Stop request for a hand-off is made only when the user said more than the automatic record keeps (a prompt between the first and the latest, or a very long one); agents are told that they already have the memory, or that there is none, and the rules no longer send every agent to `memory.list` and `continuity.brief` at the start (agents without hooks still look once). In the hand-off from Antigravity to Claude Code: same passes, about 40% fewer tokens. The resume pack keeps the task through any number of "continue" sessions (the last substantial ask, besides the newest two), puts the user's words before an agent's hand-off, and says when something was cut. Run `automemory connect <agent>` again to refresh the rules in a project.

### Fixed
- CI: Linux jobs install the D-Bus headers the OS keychain needs, the gateway job uses the Node version Wrangler requires and shows Wrangler's log when it does not start, and tests with shell-script stand-ins are Unix only. The release workflow gets the same fixes.
- Another session's edit was told twice at a prompt when Tracewise is installed: the digest now leaves out files Tracewise names, and Tracewise's list is cut to five changes with a count of the rest.
- Asking Tracewise for a long history always failed with "did not answer": its output was read only after it exited, and more than 64 KB blocked it.
- A rule or next step an agent wrote in the brief reached the next session's prompt without saying so; it now reads "unverified, written by <agent>", as a person's items do not.
- Decisions an agent recorded before the trust fix stayed "verified": a one-time migration (schema 24) turns them into the agent's claim. A person's decisions keep their tier.
- A session that was killed, crashed or hit a usage limit left nothing for the next one, because what the user asked became readable only at Stop. The prompt hook now saves it at once; Stop writes over the same note.
- Text an agent wrote (a hand-off note, a brief rule or next step, a decision) was copied into `CLAUDE.local.md`, which Claude Code loads as instructions. That file now holds only what the user said, what a person recorded or edited, and what the ledger shows; agents' notes stay in the hook's resume pack and in `continuity.brief`, which the file points to. Trade-off: where hooks do not run, an agent's status and next step are no longer in the file.
- Two agents could overwrite each other through `memory.update`: it now takes `base_version` and refuses when the note has moved on (optional, so a call without it behaves as before). The "Last session" line also says when the code has changed since that session stopped (its commit against the current one).
- A decision recorded by an agent was saved as tier 2 "Verified" and recalled as `verified`, although nothing had checked it; any fresh agent note was recalled as `verified` too. An agent's decision is now a tier 4 claim labelled with its author (it takes one of the capped recall slots, and `trust_policy = "strict"` withholds it), and only a person's or a checked note is `verified`. Decisions stored before this keep their old tier. A person's decision is unchanged. The context view and the constitution mark an agent's note "unverified, written by …" and no longer call the list high-confidence or verified by tool runs.
- A task set in one session and followed by sessions that only said "continue" was lost: the goal was cut at 600 characters, a session that edited files saved only its file list, and a talk-only note was hidden once a newer editing session existed. The goal is now kept to 1,500 characters, an editing session also saves what the user asked, and the resume pack carries the last three asks of any session, oldest first. In the real-task eval the two long tasks went from failing to passing at once.
- A session that only talked (read, answered, no file edited) now hands the user's words to the next session. Before, only edits left a checkpoint, so a rule stated in a read-only session ("background for later") reached nobody; the real-task eval found it in three of three AutoMemory misses. The checkpoint holds the user's first prompt and latest ask (secrets removed, 60 characters or more) and the resume pack shows it as "Last session asked … no files changed", never in place of an editing session's checkpoint. This text now syncs through the encrypted vault like other checkpoints. The eval's "shown" label used the whole transcript, so the agent reading the code counted as memory showing it; it now uses what the hooks hand a new session.
- A backup that can read a repository but not write to it (someone else's repository, or a sign-in without push rights) now says so in the status ("you can read this repository but not write to it: use a repository you own…"), not only "403". `connect codex` also says that `codex exec` never asks to trust a project, so the folder must be added to `~/.codex/config.toml` first.
- A token alone in a backup address (`https://ghp_…@github.com/…`) is now treated as a credential: the setup warns, and the address is shown and stored without it in the status and restore hint. Before, only `user:token@` was recognized, so a token-only address was printed in plain text.
- A file kept in place with `library link` is no longer limited to nine document types: Cursor rules (`.mdc`), `.cursorrules`-style files, a skill's scripts and extensionless files travel with the backup too (text only, secrets still refused). Before, they were skipped without a word at `link` time, so a gitignored `.cursor/rules/x.mdc` or `.claude/skills/x/scripts/run.py` never reached the backup. `.env*`, key and certificate files are never taken, even when a glob matches them. Managed files (`library add`) stay documents. `tests/scenarios/skill_backup.py` now restores the backup before the repository is cloned and checks skills with their scripts, an instruction file, Cursor rules and a note, all ignored by git, plus that a pattern catches files created later and that a delete stays local.
- A session that changed files only from the shell (`printf > f`, `>> f`, `tee`, `sed -i`) left no checkpoint, because only edit tools counted as edits; the next session then got no "Last session" line. The digest now reads those commands (a guess from the words: no `cp`, `mv` or `rm`, no quoting rules). Found in the Claude Code live check, where the agent wrote its files with `printf`.
- Antigravity's MCP calls were all logged as `call_mcp_tool`, so the activity log, stats and the T13 check could not tell which AutoMemory tool it used. They are now named like Claude Code's (`mcp__automemory__library_get`). Found running trial T13, which now passes with Claude Code and Antigravity (Codex was at its usage limit). The T13 checker also opens a WAL database when no AutoMemory process is running.
- A sync started while another pass held the vault lock gave up at once and still said it worked, so a change made after that pass began waited for some later sync (found: a skill edited on a second computer right after a session start did not come back, because the session-start hook's own pass held the lock). A pass now waits up to a minute for the running one, then runs. New scenario `tests/scenarios/skill_backup.py`: a git-ignored skill kept with `library link` reaches a second computer through the git backup, in place and encrypted on the remote, and an edit made there comes back.

### Added
- Since your last prompt (multi-agent plan M3): a running agent is told, at its next prompt, what other sessions changed meanwhile: decisions recorded on the project (who decided, what it replaced, an agent's proposal against a person's decision) and new notes on files the session read or edited, with author, tier and id. At most 5 lines, each change once, nothing on a quiet project, no model call. Claude Code and Codex get it on `UserPromptSubmit`, Antigravity on its next step. Before, a decision Codex recorded reached a running Claude session only if Claude happened to ask (`decision.get`) or after 25 prompts.
- A decision you read changed (multi-agent plan M4): when a session fetched a decision (`decision.get`, or `automemory decision get` from its shell) and another session replaces it, the digest leads with "a decision you read changed", the new decision and the one it replaced, and asks the agent to check work that relied on the old one. Also fixed in the digest: a session that had only read a topic counted as having recorded it, which hid a sibling session's change to that topic.
- Topic ownership (multi-agent plan M5): a decision an agent records over MCP holds its topic while that session is live, so another agent's decision on it no longer flips it mid-task. The other agent's is kept as a proposal ("proposed" in its MCP reply, a `decision_override` item in the Inbox), and the holder's next prompt asks it to adopt it or leave it to a person. The hold ends when the agent disconnects, its session ends, a person decides, or after 30 minutes of silence. `automemory decision record` says which session holds the topic.
- Lineage on notes (multi-agent plan M6): `memory.save` records which notes the agent recalled that the new note resembles (`derived_from`), and recall labels such a note as a copy, not a second source. A copy of an untrusted-origin note stays untrusted. Tidy says when a repeat came from the same note ("one claim, not a confirmation") and files a near-repeat that says the opposite as a contradiction for a person instead of a repeat to archive. Approving a contradiction now archives the side ruled out (it did nothing before), and contradictions are never approved in bulk.
- Multi-agent eval (multi-agent plan M7, harness): `tests/eval/multi_agent.py` runs 20 ParallACT-style task pairs (10 contradictory, 10 complementary) on a seed shop, two agents at once in separate worktrees, merged and verified, across the arms off, memory, digest, ownership and sequential, and reports joint pass rates with Wilson intervals and paired bootstrap deltas. `selftest` (every verify fails on the seed and passes on a reference solution) and `mechanics` (scripted agents: each arm differs exactly where it should) run in the suite. New `[coordination] since_digest` and `topic_holds` settings (both on) let the arms switch M3/M4 and M5 off. No real-agent numbers yet.
- Gemini CLI hooks: `automemory connect gemini-cli` now also writes Gemini CLI's hooks (SessionStart, BeforeAgent, BeforeTool, AfterTool, AfterAgent, SessionEnd, PreCompress) into the same `settings.json` as the MCP entry, with timeouts in milliseconds, and `disconnect` removes them. Before, Gemini CLI had MCP only, so the prompt digest, the guardrails and the session end never reached it. The hook answers in Gemini's schema (`hookSpecificOutput.additionalContext`; an "ask" becomes a deny with the reason, since Gemini has no ask).
- Multi-agent eval: agents are connected globally inside the throwaway home (a workspace connect wrote config into the main checkout, which the agents' worktrees did not have, so no agent saw AutoMemory), and Gemini CLI token counts are read from its JSON stats.
- Multi-agent eval: a timeout now stops the agent's whole process group (only the shell was killed, so agents kept running and retrying for hours), time is measured on a monotonic clock (a sleeping laptop inflated it), and a run where an agent got no model output (quota, outage) is recorded as invalid and left out of the report instead of counted as a failure. Found by the first Gemini CLI pilot, whose results are void for these reasons.
- Antigravity CLI: AutoMemory's MCP tools work again. agy 1.5.20 drops every tool whose name has a dot (`decision.record` fails its `^[a-zA-Z0-9_-]{1,64}$` check), so it was shown none; an `--agent agy` server now lists `decision_record`, and every server accepts either spelling. Found running agy in the multi-agent eval.
- Multi-agent eval runs Antigravity CLI: `--home-file` puts its settings (`modelProvider: gemini`) in each throwaway home, tokens and the conversation id are read from its stream-json result, and its AutoMemory calls are counted from the stream (what a hook injected is not visible there, so digests are left blank, not 0).
- Since your last prompt: the digest also names files another session edited that this session read or edited, compared from each checkout's root so two worktrees match. Agents that never call the MCP tools are now told something: in the eval they left no decision or note, so the digest stayed silent.
- Multi-agent eval: `{peer}` in the agent command is the other agent's worktree (`--add-dir {peer}` for Claude Code), so an agent told the other changed a file can read it; headless Claude Code denied the read otherwise.
- Multi-agent eval: `--followup-cmd` resumes both sessions for a second prompt once both finished, so a prompt digest can reach an agent mid-task; each run records the AutoMemory tool calls and digests read from the agents' own transcripts (`--keep-logs` keeps the transcripts and a `usage.json`); merge conflicts name the files, and the report gives the pass rate among runs that merged apart from the joint rate. A results file from the older harness is refused rather than appended to.
- Multi-agent eval on your own sign-in (`--login`): Claude Code, Codex, agy and OpenCode keep your HOME and their own account, AutoMemory runs in a throwaway home through a wrapper and is connected per project; `--root` runs every pair in one folder (Codex trusts projects by path); Codex `--json` and OpenCode `--format json` output are read for tokens, session ids and AutoMemory calls; Claude Code's transcripts for the run are moved out of your home.
- Multi-agent eval, first two-round results (30 Nov 2026): Claude Code on gemini-3.5-flash-lite, no arm differs from off; Antigravity CLI on gemini-3.8-flash-low, memory +20% (+5 to +40) and digest/ownership +15–17% over off, near the ceiling with one run per pair. Details in docs/research/2026-11-26_multi_agent_memory.md.
- Multi-agent eval: the connected arms register the repository as a project (a global connect registers none, and AutoMemory ignores unregistered folders, which voided the first Claude Code run), and `run` refuses to start unless `mechanics` passes.
- The hand-off carries the session's goal: the prompt hook keeps the session's first prompt (its task) and its latest one, secrets removed, and the hand-off and the next session's resume pack lead with them. Before, a new session was told which files changed but not what the work was or what the user had decided.
- Multi-agent eval, session suite (`--suite sessions`, `tests/eval/multi_agent/sessions.py`): work carried into a new session (resume-cold: told only "continue"; resume-warm: the task restated without a decision session 1 was given) and a second agent picking work nobody else is doing (aware), 9 scenarios with reference solutions checked by `selftest`.
- Multi-agent eval, session-suite results (1 Dec 2026, 3 runs per scenario, own sign-ins), everything on against off: Claude Code 100% vs 37% (+63%, +37 to +89), Codex 89% vs 26% (+63%, +37 to +85), Antigravity CLI 96% vs 31% (+63%, +26 to +100). The gain is in resuming work in a new session. Details in docs/research/2026-11-26_multi_agent_memory.md.
- Antigravity CLI: the session's goal reaches the hand-off. agy sends the prompt as `lastUserInput`, which the prompt hook did not read, so agy sessions handed off no goal.
- OpenCode hooks: `automemory connect opencode` also writes a plugin (`.opencode/plugins/automemory.js`, or `~/.config/opencode/plugins/` with `--global`) that runs `automemory hook --agent opencode` on session start, each prompt, before and after each tool, when the session goes idle and before a compaction. What the prompt hook returns (the resume pack, waiting notes) is added to the user's message, so a new OpenCode session starts with the previous session's state like Claude Code, Codex and Antigravity do; a guardrail deny or ask blocks the tool call with the reason. Before, OpenCode had MCP only and got nothing unless the model called a tool. `disconnect opencode` deletes the plugin unless it was edited. Checked end to end with OpenCode 1.19.6 against a local stub model.
### Fixed
- Hand-off: files a session changed in a git worktree were listed with absolute paths; they are now relative to the checkout.
- Antigravity: the prompt digest reached agy as "[AutoMemory] [AutoMemory] Since your last prompt ..."; the prefix is now written once.
- OpenCode: `automemory connect opencode` now works. It wrote an `mcpServers` block to `.opencode/config.json` (global: `~/.opencode/config.json`), a file and format OpenCode never reads, so OpenCode saw no AutoMemory tools. It now writes OpenCode's `mcp` block (`type: local`, command as a list) to `.opencode/opencode.json` (global: `~/.config/opencode/opencode.json`), and `disconnect` removes it and the old entry. Found running OpenCode in the multi-agent eval.
- Multi-agent decisions, found by the multi-agent memory research and reproduced: an agent's `decision.record` silently superseded a person's decision on the same topic, and agents recording one topic at the same moment left several decisions in force (4 of 4 in a race test). Recording is now one write transaction that supersedes every active decision on the topic; an agent's decision on a topic a person decided is kept as a proposal ("proposed" in the MCP reply, a `decision_override` item in the Inbox; approving puts it in force). "human" and "room" are no longer accepted as an author from an MCP call or an unproven `--agent room`. A superseded decision is no longer recalled as a verified fact (its note was left active before). `automemory decision record` says when its decision was only proposed.
### Fixed
- `cargo test` failed on a fresh clone: the Antigravity reader's fixture database was never committed, because `.gitignore` drops every `*.db`. Fixture databases under `tests/continuity/fixtures/` are now kept. Also: the workspace `repository` address pointed at the wrong account and was not inherited by the crates (cargo warned on every build), and one clippy warning in `setup.rs` is gone; clippy is clean.
- Git backup did not start when an agent turn ended, so the notes of the last turn waited for the next prompt (or never left the computer if the session was the last of the day). The turn end now starts a backup, and a request that arrives inside the 20 s window schedules one catch-up pass instead of being dropped. Found by a soak test (100 notes in 10 minutes: all on the remote, at most 4 behind, restore 100/100).
- Git backup to a new remote was empty: a database that had already synced to one remote believed everything was sent, so a recreated repository, another provider, or a database restored on a new computer received nothing, and the new remote also refused later changes because this computer's announcement was not in it. A change of remote now clears the sent-state and re-announces the computer, and setup warns when the remote does not hold everything yet. Found by testing against a real GitHub repository.

### Fixed
- Git backup completeness, found by restoring a real backup and comparing it with the database: a project whose folder is not a git repository (and a second registration of the same repository) now gets a sync key, so its notes, decisions, hand-offs and traces are backed up; before, they were silently left out. Data that still cannot be carried (rows filed under an unknown project id, notes from unregistered folders) is listed with the reason and the fix in the status, `doctor`, the Sync card and Home, and the status reads "partial" instead of "working". New `automemory project adopt <id> <project>` re-files such rows. An ssh remote that uses a `~/.ssh/config` alias is recognised as its provider.

### Added
- Git backup on any git server (GitHub, GitLab, Bitbucket, your own): `automemory backup git setup | status | now | verify | restore`, a "Git backup" card on the Sync page (setup wizard with the password, the recovery phrase shown once, status, back up now, check the restore, turn off), a Home warning when it fails or is a week old, and a `doctor` line. Setup checks the address (command-running forms refused, tokens hidden), warns when the repository is public or not empty, and proves the first copy restores; restore proves the phrase opens the backup before it changes anything. Every sync pass now records when it worked or why not. Spec: `docs/specs/git-backup.md`.

### Added
- Dashboard, file changes from Tracewise (read-only): a "Latest file changes" card on Home, a "Recent file changes" card on Agents & Locks (with "All projects" meaning every registered project, each row labelled), "Files this session changed" in the session replay (joined on the session id), and "Files this note is about" in the note dialog. New `GET /api/changes` with a five-second cache. Plan and rules: `docs/specs/dashboard-changes.md`.

### Fixed
- `automemory stats` and the Home card count "edit collisions prevented" again: it had stayed at zero since the locks moved to Tracewise. The hook now marks refusals made by Tracewise in the audit row.

### Added
- Dashboard: clicking a note or decision card opens a dialog with its full text, every field (type, scope, status, confidence, importance, freshness, times, version, id with copy), all tags and mentions, technical details, and actions (pin, archive or restore, Edit). Edit and the pencil on the card open the same dialog as a form (title and full text). Escape now closes any dialog wherever the focus is.

### Changed
- Dashboard, responsive pass: a five-slot bottom bar on phones (Safety, Sync & devices, Theme and Help moved under More; Sync was unreachable before), a compact top bar, an icon rail on tablets and the full sidebar from 1280 px, bottom-sheet dialogs, 44 px touch targets, `dvh` and safe-area aware layout, a fade hint on scrolling tabs. The browser smoke test now checks overflow at 375, 768 and 1280 px. Plan and findings: `docs/specs/dashboard-responsive.md`.

### Added
- `automemory companion [status|install|auto|on|off]` for the Tracewise companion: state, probe time, duplicate-hook warning, and a checksummed install from Tracewise's release (macOS, asks first). The installer asks once. `doctor` shows the companion's version, API and answer time; `connect` removes Tracewise's own hook registration for the agent, since AutoMemory's hook now calls it.

### Removed
- AutoMemory no longer locks files. Locks, shell-write tracking and collision notices come from the Tracewise companion; without it nothing is locked. Gone: the lease tables (schema 23 drops them), MCP `lock.acquire` and `lock.release` (47 tools now), the `[locks]` settings, `[defaults] auto_lease`, `[companion] own_locks`, the idle-holder watcher in `serve`, and the lock scenarios. `automemory locks`, `unlock`, `stop`, MCP `lock.status` and the dashboard's locks list/release now ask Tracewise.

### Added
- Optional Tracewise companion: the hook calls `tracewise hook --neutral` inside itself (strictest decision wins, fails open on missing, slow or other-API Tracewise), `[companion]` config, a `doctor` line. `own_locks = false` hands locking to Tracewise; the old locks stay until the next phase. Nested call costs about 3.5 ms.

- `automemory eval recall [file]` scores recall@5, nDCG@10 and MRR per query kind on a labelled set; a 40-note, 48-query synthetic starter set is in `tests/eval/recall/` (baseline recall@5 0.938; paraphrase queries 0.750)
- Research report on improving the memory system and a 15-item plan in the roadmap; decisions recorded for write policy, tier caps, decay and what is deliberately not built
- Keyword recall retries with developer-vocabulary synonyms when a question finds nothing with all its words (`[retrieval] synonyms` adds project groups; `AUTOMEMORY_NO_SYNONYMS=1` turns it off): on the synthetic set paraphrase recall@5 0.750 to 0.917, overall 0.946 to 0.982, about 0.1 ms more per recall at 5,000 notes
- Long tasks across agents: another agent's unchecked note is now recallable in a capped, labelled slot (`trust_policy = "strict"` keeps withholding it); a compaction makes the next prompt hand the brief and decisions over again; hand-off files are project-relative; `tests/scenarios/long_task.py` runs the whole story
- Found in the first live two-agent run (Antigravity then Codex): a decision or note written through an MCP server that the client started outside the workspace was saved as global, so the next agent's resume never showed it; it now goes to the project where that agent's hooks last saw it working (within 6 hours)
- The session distiller no longer writes "N events became M steps" notes for sessions that touched no file and resolved no failure, and its notes can no longer rank as verified facts (confidence stays under 0.95)
- `automemory reset [--include-backups] [--yes]` deletes all AutoMemory data (every project's notes, decisions, brief, library, local sync vault). It needs a human password that exists and matches (it refuses when none is set, and an agent has no terminal or password), asks for a typed confirmation, and refuses while the daemon or an agent has the database open. Settings, the password, the device id, agent registrations and (unless asked) backups stay
- `automemory decision record` only counts as a person's when run in a terminal or with the human password in the environment; from an agent's shell it is recorded as written by `shell` (the live run showed Claude's decisions labelled "Decided by: Human" and exported as a person's)
- `--project auto` on `automemory decision record|get` means "this folder's project" (agents copy it from the hook commands); it used to create a project literally named `auto`, which left two active decisions on one topic
- Files in the system temp folders no longer take locks or appear as "holding" in a hand-off
- Long sessions are told the brief again after about 25 prompts or 3 hours (Antigravity: 120 steps), because only Claude says when it compacts; a compaction on Claude still triggers it at once
- A decision that brings back something the brief rules out (by shared words; the project's own subject word alone does not count; a decision that says "no" to it agrees) is recorded with a warning to the agent and a `rule_conflict` item in the Inbox for a person; it is never blocked
- The author of a command run from a shell is found, not typed: a person at a terminal (or with the human password in the environment) is `human`; otherwise the nearest known agent in the process chain (claude, codex, agy, cursor, gemini; one table line adds another), then the agent's environment variables, then `shell`. It applies to `decision record`, `note` and `memory save`: an agent running `automemory note` used to write a trusted human note that was exported into every agent's instructions; it is now an unverified note labelled with its name
- `automemory tidy [--dry-run]` and a nightly run in `serve`: repeated notes, notes about files that are gone and unused notes are put in the Inbox for you to approve; nothing is archived by the pass itself; `doctor` shows when it last ran
- Reads without a named project (`memory.recall`, `memory.search`, `memory.list`, `memory.about`, `decision.get`, `failure.list`, `trace.list`, `preference.get`) go to the project of the folder or the agent's last project, so a session never receives another project's decisions and notes (a Ledgerly session was told to resolve a "no-tax decision" that belonged to another project)
- Locks, the task queue, rooms, preferences, stats and the Inbox listing now also default to the folder's project: with no project, `lock.acquire` collided with other projects' locks on the same relative path (`src/app.py`) and `lock.status` listed all of them
- The resume pack's "Last session" line drops the next step frozen into the old checkpoint when the brief has current next steps
- At the terminal, `decision list`, `memory list` and `memory search` default to this folder's project (`--all` for everything); `decision show` / `decision get` accept a decision id, and `library list` works as `library ls` (an Antigravity session guessed all three)
- The ruled-out check no longer flags agreeing decisions: it judges the ruling by its first sentence, needs three shared words (or two that are a quarter of it) for a long ruling, and treats "invoice", "invoicing" and "invoiced" as one word (seen live: integer-cent pricing was flagged against "no floating-point money" because of the word "point")
- When an agent ends a turn (Stop) its locks shrink to 60 seconds (`[locks] stop_grace_seconds`, 0 turns it off) instead of waiting out the 10-minute idle time, so another agent is not kept out after the first has finished; any new activity of that session restores the full time (an Antigravity session stopped and waited on a finished Codex session's locks)
- Trust tiers cap result slots: agent claims and untrusted notes asked for with `include_untrusted` take at most a third of the slots
- Staleness by age depends on the kind of note: decisions, preferences and person-written notes never read `stale` by age alone; facts 30 days, lessons and warnings 90 (it used to be 14 days for everything)
- `memory.recall detail: "index"` returns short rows without bodies; every recall is recorded in the audit log with the tiers served
- `memory.save` keeps notes that only restate the repository (layout, overviews, standard commands) out of recall as candidates, with the reason
- More secret shapes redacted at write (Slack, Stripe, Google, npm, SendGrid, GitLab, Hugging Face, URL passwords, AWS secret keys)
- `automemory export` / `import`: versioned JSON of notes and decisions (tier and evidence kept) and a Markdown folder; import never overwrites and needs the password
- `automemory backup drill` proves the newest backup restores; the daemon saves a daily backup and runs a weekly drill; `doctor` shows the drill's age; restore checks its own copy before swapping
- Clippy-clean again (`-D warnings`)

## Foundations

- Worktree-aware project resolution, shared leases; committed
- `connect`/`disconnect` for Claude Code and Codex (hooks + MCP), Codex via `config.toml`; refuse unparseable configs, atomic writes
- Dashboard origin/host guard; human password on proposal decisions (dashboard, CLI, and MCP refuses agents); UI prompts once per tab
- Lease acquisition atomic across processes; migrations atomic and loud; poisoned mutex recovers
- Guardrail precision (printed text, here-documents and file content are not commands) and bypass coverage; warnings now reach the agent as hook context
- CodeIntel via codebase-memory-mcp (answers "unknown" when the engine is absent); `doctor` checks engine version and installed hooks
- Automatic `Session checkpoint` memory on Stop; `automemory overlap` for pre-merge file overlap; revert/contradiction staleness covered by PostCommit and the consolidation worker
- Dashboard Agents & Locks page (`/api/coordination`)
- Delta sync wired into the daemon pass; fixed two bugs found by wiring it (edits were never pushed after a pull; old delta files looked like conflicts)
- Hook opens the database without re-running the schema: end-to-end p95 21 ms → 9 ms
- Sync gateway: webhook signatures verified, unsigned test payload only with the dev flag, constant-time admin secret
- `tests/` directory: contract, guardrail, collision, lifecycle, password gate, dashboard, CodeIntel, latency, eval harness, live checklist

## Automatic locking

- Session-bound leases (heartbeat on any activity, SessionEnd releases, idle TTL 600 s); per-path ignore policy (`[locks] ignore`)
- Shell write prediction; `git status` reconciliation with retroactive leases and PostToolUse warnings
- Prompt hook lists files other agents hold; `locks --coverage` and `doctor` coverage line
- Watcher alerts for changes under an idle holder's lease (dashboard)
- Antigravity hook output follows its documented schema (found by a live run: PostToolUse `note` was rejected); notes delivered on PreInvocation
- `mode set` / `skill` used the folder name as the project while hooks used the registered project (live run: Strict was set on `automemory`, hooks ran under `auto`, so nothing was denied); both now use `project_slug_for_dir`
- `connect agy` registered hooks twice (workspace + plugin copy), so every agy event ran and was recorded twice; plugin copy removed
- Antigravity: single hook registration (global or workspace), safe merge into an existing hooks.json, CLI + App + IDE skill paths, no stale plugin copies; hooks always answer in schema and fail open; duplicate registrations replay one reply; `disconnect all [--everywhere] [--dry-run]` removes every AutoMemory registration; `connect` no longer overwrites a user's git post-commit hook

## Sync, resume and retrieval modes

- Stable `project_key` (git remote / root commit) on projects; deltas carry it and map to the local project on apply
- Op-log as the only sync path; pull on SessionStart (2 s budget), push on SessionEnd; retire last-writer-wins import
- `tests/scenarios/two_machines.py`: two HOMEs, different checkout paths, one shared vault
- Resume pack (`automemory resume`, `memory.resume`, shown once at session start) and hand-off bundle (branch, sha, dirty files, next step)
- Sync baton, checkpoint, review-proposal and doc kinds; `automemory sync bootstrap` for a new machine
- `[retrieval] mode = keyword|hybrid`; `EmbeddingProvider` v2 (model id, batch, local); vectors per (memory, model); lazy indexing during hybrid search (a background reindex in `serve` is not built; use `embeddings reindex`)
- Providers: `ngram`, `ollama`, `openai`-compatible, `exec` (any command); `automemory embeddings status|test|reindex|use|off|eval`; `tests/scenarios/embeddings_modes.py`

## Shared knowledge across agents and IDEs

- `build_rules_view`, `export-rules`, session-start refresh, `disconnect` removes the block; `tests/scenarios/rules_export.py`
- `automemory note`, dashboard **+ Add memory** (`POST /api/memories`)
- Dashboard "Project brain" page (plain-language Decisions / Conventions / In flight; which agent saw what)

## Dashboard UI/UX redesign

- First-run tour (CLI + dashboard): brief for an implementing agent in [onboarding tour spec](docs/specs/onboarding-tour.md) (L1 shared core, L2 CLI tour, L3 dashboard, L4 agent notice)
- P1 foundation + Home, P2 Project brain, P3 Agents & locks + Inbox, P4 Sync wizard + Safety, P5 polish, §12 Light theme (WCAG 2.2 AA), §14 Cleaner/calmer `ui-ux-pro-max` pass (progressive-disclosure step editor, global form boundaries, mobile TopBar, vector icons)

## Configurable embeddings and secure keys

- E1 `secrets.rs` on the `keyring` crate (encrypted-file fallback only without a keychain); `embeddings key set|status|remove`; master key written through keyring, not the command line, `embeddings key set|status|remove`, master key off the command line
- E2 profiles + preset catalog, `embeddings profile add|list|use|remove`, `embeddings models` (lists installed Ollama models); the flat fields stay as the `default` profile
- E3 `/api/recall*` (all writes behind the human password, keys write-only) and a real Recall settings page
- E4 indexing with progress, retries, daily token cap and cost estimate, cancel, unused-vector cleanup (`embeddings reindex|clean`, `/api/recall/index`)
- E5 native Cohere/Voyage/Gemini adapters (see I7). ONNX is not planned

## Control everything safe from the dashboard

- U1 `policy.rs` tiers + route audit test, job runner (`/api/jobs`, Jobs tray), indexing on it, local indexing without password
- U2 Settings > Tools / Health (doctor, export-rules, hand-off, sync pull, docs rescan, graph index, eval, backup); logic reused via subprocess (`run_self`) and library calls, no separate `ops/` module
- U3 Agents > Set up an agent (preview, connect, disconnect)
- U4 Decisions view; restore, pin, veto, revoke in Project brain
- U5 Settings > Locks and Data; activity log view

## Quality, proof and reach

- N1 Proof: eval harness with/without AutoMemory, published numbers, CI gate
- N2 Optional LLM helper: conflicts, duplicates, session distill (proposals only; one profile). Staleness without an LLM: Tidy up flags notes that mention files that no longer exist
- N3 Memory hygiene UI: confidence, last used, never recalled, bulk archive
- N4 Agent matrix test: 13 agents connect, get their instruction file and disconnect cleanly. Hooks/contract fixtures for Cursor, Windsurf, Gemini CLI, Copilot still need recorded real payloads (they stay experimental, MCP + rules only)
- N5 Team sync (first step): records carry their author, notes from a teammate show "from <name>", approved notes arrive active and unapproved ones stay candidates (tested with two people on a keyed vault). Not built: per-person trust tiers (a receiver-side overlay is needed; clamping the record itself makes fingerprints diverge and creates false conflicts), person setting UI
- N6 Performance gate in CI (hook latency, recall, binary size)
- N7 `automemory update` (asks first, verifies .sha256, refuses unchecked downloads; scenario with a mock release server), installers verify checksums, `scripts/make_formula.sh` prints a Homebrew formula. Not done: Apple signing/notarisation (needs a developer account), publishing the tap
- N8 Hardening audit of `serve/`, sync and export-rules. Fixed: plaintext sync deltas accepted by a keyed vault (forged trusted memories), `is_loopback` substring bypass (`localhost.evil.com` skipped consent and redaction), export-rules following symlinks out of the repo, unbounded backups, agent name as CLI flag. Not covered: fuzzing the hook JSON parsers

## Improvements

- I1 Value report: `automemory stats`, `/api/value`, Home "Last 7 days" card (figures come from existing rows; sample data excluded)
- I2 `automemory hooks record on|off|status` saves redacted payloads; `tests/contract/record_to_fixture.py <agent>` turns them into a golden contract fixture. Fixtures for Cursor/Windsurf/Gemini/Copilot still need recordings from real sessions
- I3 Trust overlay for teams: a teammate's pin arrives active with a `team_pin` request; approving restores their exact record, so no sync conflicts or bounced copies (tested incl. teammate edits). Person name is set by AUTOMEMORY_PERSON or git user.name; no settings UI
- I4 Browser smoke test (Playwright): 21 pages x light/dark, password prompt; skipped with a message when Playwright is missing
- I5 Lock hints from `/api/policy`: `<Button lock="/api/...">` shows a lock when the server says Protected; a path missing from the table logs an error that the browser smoke test fails on. Placed on the main Protected buttons (11), not every one
- I6 `automemory backup [create|list|restore]` (restore keeps the old DB as before-restore-*, refuses while in use or for damaged files); doctor shares the backup code (newest 10 kept) and warns about unreadable copies
- I7 `[llm.profiles.*]` (CLI `llm profile add|use|list|remove`, `key-set --profile`, `/api/llm` profiles, Tools card with a setup picker; keys under `llm.<name>`) and native Cohere/Voyage/Gemini embedding adapters (query vs document input types, presets). Request shapes follow each vendor's published API and are tested against mock servers only; not run against the live services
- I8 Seeded mutation fuzzing on stable (no nightly/cargo-fuzz here): `crates/automemory-core/tests/fuzz_like.rs` (shell parser, write-target prediction, guardrails, redaction, LLM JSON, delta files) and `tests/scenarios/hook_fuzz.py` (garbage into the real hook). Found and fixed: ~8000 nested `$((` overflowed the stack and aborted the hook (commands after it went uninspected), 60000 nested made the hook hang for 30 s+. Now cut off at depth 40 and blocked. Not done: coverage-guided cargo-fuzz in CI
- I9 (written, NOT run on Windows): `automemory update` supports Windows (zip, rename-aside swap), Unix-only tests are gated, git post-commit hook path uses forward slashes, test harness knows .exe/USERPROFILE, and CI has an advisory `windows` job (build, cargo test, update/registration/agents_matrix/hook_record/hook_fuzz scenarios). Make it required after its first green run; expect fixes. Known gaps: the `dirs` crate ignores HOME overrides on Windows, hook commands assume the agent runs them through a shell that accepts a quoted path, exec handlers need `sh` (Git for Windows)
- I10 Cosmetic backlog: decision cards show the title and "Why:" only, Home agents line no longer repeats the number, Activity is its own page (filters, linked from Settings and the Advanced menu); smoke test covers `/activity`

## Planning rooms people use

- R1 Start a room from the dashboard (topic, question, invited agents, evidence picker, scope, constraints); the prompt hook tells an invited agent once per turn, with its own session id; `room.join`/`room.status` return the brief. Brief kept in `sync_kv` (rooms do not sync)
- R2 Human notes in a room; edit the plan (decision, steps with owner/files/check, persistent drafts, `edited_by_human` provenance) before approving
- R3 Tasks with order/owner/files/check and live state on the room page; claiming locks files and submitting releases them; Revise → follow-up room supersedes prior decision and cancels unclaimed tasks
- R4 1–3 rounds, multi-critic rotation, 30-min turn timeout with Skip turn / End room; live WebSocket `room_updated` updates

## Continuity

- C1 Brief store (schema v15) + `continuity.brief` tool + injection in the resume pack (token budget `[continuity] inject_tokens`) + rules text + `automemory continuity` + brief sync with "from <device>" labels. Also fixed: a config.toml that does not parse now locks the human gate (it used to switch the password off) and `doctor` reports it
- C2 Reader trait + registry + `testkit` contract, Claude Code reader (jsonl, incremental by byte offset, thinking/tool output/side chains never kept), archive with FTS5 (schema v16), importer (secrets and home folder removed, 4000-char clip), `chat.search`/`chat.get`, `automemory continuity sources|enable|disable|import|search|history-forget`; opt-in per agent in `[continuity] read_chats`. Checked on a copy of the real chats: 13 sessions, 234 messages, no secrets found
- C3 Antigravity reader: conversation databases (protobuf steps decoded by path), workspace match, title from annotations, the agent's own plan files as artifacts, tool-call notes searchable only through chat.get. Checked read-only on your real chats: 9 conversations found, 8 imported (2,082 messages). Format notes in docs/research/antigravity_chat_format.md
- C4 Dashboard Continuity page (opt-in, import, brief editor, preview, Hand off now)
- C5 Deterministic drafter + confirm flow
- C6 Automatic triggers + manual history sync
- C8 Continuity eval (golden chats, floor 0.8), optional LLM drafting (`llm run brief`, drafts only), dashboard history sync + stale hint + AI-helper button; live trial T12 prepared (`tests/manual/t12_check.py`) but NOT RUN: needs you

## Project library

- L1 Store (schema v17), secrets check, deterministic tiers, CLI (`automemory library add|new|ls|show|search|rm|history`), MCP `library.list/get/search`, session-start index
- L2 `.automemory/library/` copies with INDEX.md (kept out of git status through `.git/info/exclude`, `[library] exclude_from_git`), files kept in place from global config `[library] files` (any git state), edits taken back, doctor check; event-driven by hooks and `library sync` (no always-on file watcher)
- L3 Vault sync of library files as a `library` record kind (encrypted deltas, same key as the vault; removals travel as markers; personal files stay; both-changed files keep yours, theirs parked in `.automemory/library/_incoming/` with an Inbox item; kept-in-place files are written in place on the other computer and never overwrite a different local file)
- L4 Dashboard Library page (tree, summary/outline/whole-file tiers, new/edit/remove, history and restore, git-status banner, sync folder, files kept in place) and library files on the Documents page
- L5 `library.put` (agent's own files, no overwriting yours, no secrets, 100-file cap), `library.propose` (Inbox item with a diff, applied only when a person approves, never in bulk, 5 waiting at most), `library:<path>` citations in brief items and room evidence, `library add --move` says whether git tracked the file

## Consolidation

- K1 One approve/reject path for Inbox items (fixes approve-all), shared reader helper, one spawn helper, one `clip`, remove 5 redirect pages (the two empty tables stay: `sessions` is written by the demo data and `session_notes` is a short-lived lock-note buffer, empty between sessions)
- K2 `memory.search {scope}`, `memory.list {view}`, `continuity.brief {action: handoff}` (baton), 10 names retired but still answering, a test that fails when a tool is not taught in the rules text (instead of generating the text)
- K3 Skills/traces/failures written once per thing (stable ids; grep/diff exit 1 is not a failure), `memory prune` and a doctor line for existing duplicates (on the maintainer's database a dry run finds 8,880 skills and 168 traces; not run for him), one Activity page with tabs (old links forward), one Models page for the search model and the AI helper (the two screens are merged; their routes stay separate)
- K4 Graph tools and the Graph page dropped (the codebase-memory server covers symbols; backend routes and the "Index the code graph" job stay). Reviews were NOT turned into rooms: a review is a diff with a test verdict, a room is a plan with a human verdict, so the mapping would lose the test gate; the three review tools are only hidden from the tool list
- K5 One place for documents: the Library page and `library.list/get` also show the project's own documents found in the repository (source repo; the Documents page and `doc.list/get` names are folded); the Rules page became a card on Project brain; cloud-sync commands hidden and gated by AUTOMEMORY_EXPERIMENTAL_CLOUD; legacy `sync export/import/restore` hidden. NOT done: the scanner and watcher still index repository documents separately from the library files (a deeper merge would rework retrieval), and the legacy vault code is hidden, not deleted

## Identity and removals

- Y1 Agent name stamped by the server (`automemory mcp --agent <name>` written by `connect`, which also upgrades an older Codex entry); a different `agent` argument is ignored and written to the audit log as `mcp.agent_mismatch`. Entries made before this keep trusting the caller's name until `connect` is run again
- Y2 A room proposal cannot be critiqued by the server connection that made it, whatever session id the call uses (other "same author" rules are about person versus agent, which the name does not affect)
- Y3 The client name from `initialize` is recorded; `doctor` ("Checking agent identities") flags another program on an entry and entries with no agent name
- Y4 Records written through a configured server carry its name; an unconfigured server of a known agent (Claude, Antigravity, Codex, Cursor) fills in the name from its client when the call gives none
- Y5 MCP servers re-execute themselves after an update (Unix): before serving a request the server checks whether the installed file was replaced and, if so, becomes the new binary on the same pipes and answers that request itself; a new file that does not answer `--version` is ignored; at most 5 restarts per process. Servers started before this version still need one manual restart (`doctor` names them)
- Y8 Session checkpoints say what happened: files edited (relative), tests passed/failed, what is still failing, the brief's next step. Also fixed: the digest never saw Antigravity's `Path` or Claude Code's `file_path`, so it reported "edits across 0 files"
- Y9 Agent-written notes not recalled for 60 days rank at half (a quarter after 120) and are offered in the Inbox as "archive this?" (5 per session start, 15 waiting at most, each note once); a person's notes, pinned notes and decisions never fade; keeping a note counts as a use
- R1 Removed: the 19 retired MCP names (old names answer "was removed, use …"), cross-review (tools, queries, models and the Stop nudge; the unused `reviews` table stays in the schema)
- R2 Legacy vault and cloud client removed from the CLI and dashboard server (`sync export/import/restore/init/status/push/pull/watch`, `/api/cloud/*`, the edge branch of `memory search --semantic`); `sync pair` keeps the recovery phrase and no longer talks to a cloud. Kept on purpose: `[cloud] encryption_key` in config (it can still be the vault key), and the `link` command (hidden, superseded by the Library)
- R3 `connect` for kilo, aider, warp, devin, openclaw and hermes removed (`disconnect` still removes what an older version wrote); `connect other --mcp-file <path> --name <agent>` covers any tool that reads an MCP servers JSON file. The audit said 19 of 22 targets were untested: wrong, 13 of them have a connect/disconnect/instruction-file check in `tests/scenarios/agents_matrix.py` (still no live-agent trial), so those were kept
- R4 Own code graph code deleted (`graph/`, graph tables via schema v20, `/api/graph`, the "Index the code graph" job; `NoCodeIntel` replaces the file-hash fallback); skills are no longer written by the daemon unless `[skills] auto = true`; `plugin` and `adapter` hidden from `--help`

## Security hardening

- Agents cannot overwrite or unlock a locked preference (database rule and MCP refusal); changing the human password needs the current one
- Documents: symlinks, excluded paths and files with secrets are no longer tracked; same-named documents no longer overwrite each other; categories match whole path words
- Git sync refuses remote and branch names that start with `-`
- Rules export keeps the file's permissions (temp file, then rename)
- The extraction worker runs its SQLite batch off the async threads that serve the dashboard
- `lock list` no longer returns session ids
- Agent rules, skill and Cursor rules now say to do only what was asked: no commits, pushes, hand-offs or saved lessons unless the person asks (X8; the live trial is still open)
- Secrets are redacted at the database write boundary for memories, decisions, failures and traces, whichever path wrote them (MCP, hook, CLI, sync)
- The resume pack says its notes are recorded data, not instructions

## Verification sprint fixes, third pass

- Decisions record symbol hashes (`decision.record` with `symbols`); PostCommit marks the decision's memory `changed` when a symbol's hash moved, with no file link needed
- Schema v22 drops the unused `memory_links` table
- Planning rooms: the critique round waits for every invited agent (an agent that had not joined yet no longer gets skipped); `room show` and `room list` label sessions with the agent's name

## Verification sprint fixes, second pass

- `connect` installs a git pre-commit block (warning in the commit output; blocks only when the hook denies, in Strict mode; fails open); `disconnect` removes it and keeps a user's own hook
- PostCommit uses symbol hashes: `memory.save` takes `symbols` and records their hashes when the code index is present; such a memory is flagged `changed` only when a symbol changed
- `memory.recall` uses hybrid recall when `[retrieval] mode = "hybrid"`
- `doctor` sees this folder's Claude Code and Codex hooks, counts registrations the same way as the dry-run, and names a real command in the agent-identity hint

## Verification sprint fixes

- An agent can no longer set its own trust tier: `memory.save` ignores `metadata.trust_tier` and caps an agent's confidence below the Verified line (0.95)
- Only decisions a person recorded are exported into AGENTS.md / CLAUDE.md
- `memory.recall` returns `changed` and `stale` notes (ranked lower, with their status) and pinned notes, instead of dropping them; it also marks returned notes as recalled
- Docs corrected where they disagreed with the code (symbol hash, pre-commit gate, sync key derivation, test count, synced record kinds); results in [docs/research/verification_sprint.md](docs/research/verification_sprint.md)

## Codex and task fixes (found in the first live three-agent run)

- Codex `apply_patch` edits now take a file lease: the patch text arrives as `tool_input.command`, which the hook did not read, so Codex edits were never locked
- `hooks record` writes each payload in one write; concurrent hooks (Codex runs several at once) had interleaved and corrupted 5 of 25 saved Codex lines
- `task.next` and `task.submit` no longer require `session_id` (an agent does not know its own and Claude's first call failed validation); the agent's name plus this connection is used, the same from claim to submit
- A plan step that starts with an agent's name ("claude-code builds …", "codex adds …", "agy builds …") is assigned to that agent when the room is approved, so another agent no longer claims it first

## Recall

- A question asked in a sentence now finds its note. Before, every query word had to be in the note, so "which database do we use" and every how/what/where/why question (which also got five padding words) returned nothing; now it tries all words first and falls back to any meaningful word, best match first. Synonyms still need hybrid mode

## Sync v2

- Authority: agents cannot change, archive or restore a note a person wrote or pinned (MCP), and sync never lets a copy that is not person-authored replace one (`sync_authority` review item); two decisions for one topic from two computers become one review item
- Device identity: every computer signs its ops (ed25519) and announces its key; forged, unsigned-from-a-known-device, unknown-device and revoked-device ops are refused (`rejected` in the sync report). Schema v21 adds `sync_devices`
- `automemory sync devices` (list, `strict on|off`, `revoke <id>`): revoking rotates the vault key, wraps the new one to every other computer (X25519), and prints the new recovery phrase
- `automemory memory scrub <id> [--text …]` removes a secret from a memory, its versions and its embedding, and the next sync cleans your other computers
- `automemory sync purge-history --yes` compacts the vault to one signed snapshot and replaces its git history with one commit
- Spec: [docs/specs/sync-v2.md](docs/specs/sync-v2.md)

## Tracewise link and MCP versions

- Optional Tracewise link (`history.rs`): `automemory who <file>` shows who changed a file and why from `tw file --json`; `doctor` reports the `tw` version. Without `tw` nothing changes (`NoHistory`); AutoMemory never opens Tracewise's database
- MCP `initialize` agrees on the client's protocol version (2024-11-05 to 2026-07-28) instead of always answering 2024-11-05, and `server/discover` answers for stateless clients. Calls never needed `initialize`. `resultType` is not added: the exact 2026-07-28 wire shape was only read from secondary sources
- `skill export --agent claude|agy|all` writes verified skills where Claude Code (`.claude/skills`) and Antigravity (`.agents/skills`) read them; it never overwrites a skill a person wrote; `skill unexport` and `disconnect` remove only the skills AutoMemory exported (X5; the live read check by a second agent is still open)
- `decision.get` returns `valid_from` and `invalid_at` for the decision in force and its history; `automemory changed --since 7d` lists decisions recorded or superseded and memories added or no longer active (X6; the end date comes from the row's last change, no schema change); tests prove search never returns an inactive memory
