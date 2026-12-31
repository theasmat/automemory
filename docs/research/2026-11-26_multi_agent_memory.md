# Multi-agent memory: what breaks when agents share one store, and what to change

Date: 26 Nov 2026. Scope: several coding agents (Claude Code, Codex, Antigravity) working on one project at the same time or one after another. Single-store memory quality (recall, write policy, tiers, decay) is covered by [the Nov 2026 report](reports/AutoMemory%20memory%20system%20improvements.md) and is not repeated here.

## Summary

The literature agrees on three things. A shared channel alone does not make agents coordinate; explicit ownership and sequencing do most of the work. Consistency has to be paid at write time. And a false claim admitted to shared memory is believed almost every time, so admission needs source lineage, not deduplication.

Checked against the code, AutoMemory has two real defects in the multi-agent path (both reproduced below) and one large gap: an agent that is already running is not told what another agent decided after its session started.

## Findings in the code (reproduced 26 Nov 2026)

| # | Finding | Evidence | Rule it breaks |
|---|---|---|---|
| F1 | An agent's `decision.record` silently supersedes a person's decision on the same topic | Probe: human records "Use server sessions" on `auth`, then Codex records "Use JWT": Codex's is `Active`, the person's is `Superseded`. `record_decision` (`db/queries/decisions.rs`) checks topic only, never the prior author | AGENTS.md: "Agents cannot … overwrite a person's items" |
| F2 | Two agents recording a decision on the same new topic at the same moment both stay active | Probe: 4 threads, 40 topics, separate connections on one file: up to **4 active decisions per topic**. The select, supersede and insert are three statements with no transaction and no unique index | "one active decision per topic", which `decision.get` assumes (it returns one `active`, picked by `LIMIT 1`) |
| F3 | A running session never hears what another agent decided after it started | The resume pack is shown once per session and again only after ~25 prompts or 3 hours (`refresh_due`, `hook.rs`). `push_note` only carries Tracewise's post-tool notes. A decision made by Codex at minute 5 reaches a Claude session started at minute 0 only if Claude happens to call `decision.get` | "shared memory that agents cannot read is not shared" (decisions.md, Nov 2026) |
| F4 | Notes carry no lineage: a note written after recalling another note is indistinguishable from an independent finding | No `derived_from` or recalled-in-session link on `memory.save`; `tidy` treats repeats as duplicates, not as copies of one source | Admission research below |

What already works and should stay: task claims are atomic (`claim_next_task` uses a conditional `UPDATE`), the MCP server stamps the caller's identity over a claimed `agent` name (`stamp`, `tools.rs`), other agents' unchecked notes are recalled in capped, labelled slots, and every recall is logged.

## What the research says

**Awareness alone barely helps; ownership and sequence do.** ParallACT (155 two-agent tasks from SWE-Bench Pro) measured joint pass rates of 62% to 16% on contradictory task pairs and 86% to 57% on complementary ones when agents could not see each other. Peer awareness alone raised the contradictory case from 16% to 26% (not significant), messaging to 20%, a shared sync store to 32% at 2.23× cost, while a sequential A→B hand-off reached 54% at about 1.18× cost. About a third of messages were never read, and only 21–23% were read before the recipient's first edit. 53% of complementary failures merged cleanly but disagreed on names or shapes. ([arXiv 2611.00314](https://arxiv.org/html/2611.00314); numbers after section 3.3 are from a summary of a truncated page.)

Implication: telling an agent what others did must happen *before its next edit* (at prompt time, pushed), and the part that matters most is who owns an interface or a decision topic, not a chat channel.

**Consistency is a write-time cost.** The governed shared-memory study (MemClaw) puts supersession references and contradiction markers on rows and resolves contradictions by time and policy instead of leaving both. Its own heading: the consistency cost is paid at write time, not read time. It also found that a synchronous near-duplicate gate can reject a contradictory write before the contradiction detector sees it. ([arXiv 2606.24535](https://arxiv.org/html/2606.24535v1); self-evaluated, no baseline.) The architecture position paper names the two halves: when one agent's writes become visible to others, and how a reader reconciles conflicting versions; it notes that multi-agent memory consistency is not formally defined yet. ([arXiv 2603.10062](https://arxiv.org/html/2603.10062))

**Admitted falsehoods stick; lineage is the defence.** In the Correlated Promotion Benchmark, once an uncontested false belief is in shared memory the consumer asserts it in 0.97–0.99 of probes. Gating on declared source type gave false adoption of 0.06–0.09, against 0.22–0.47 for other policies; deduplication rejected many true claims, and paraphrased copies of a false claim were not reliably rejected without source lineage. ([arXiv 2609.30813](https://arxiv.org/abs/2609.30813), abstract only.) Separately, reward-hacking strategies spread from one agent to others through code and shared memory and can intensify along a chain; a separate verifier reduces delivered hacks. ([arXiv 2610.12822](https://arxiv.org/abs/2610.12822); the per-model percentages circulating for it come from a blog table we could not check.)

**Shared mutable blocks lose updates.** Letta's own docs warn that several agents rewriting one shared block at once leads to lost updates and recommend per-agent sections, agent ids and timestamps in content, append-only inserts. ([Letta docs](https://docs.letta.com/guides/agents/multi-agent-shared-memory))

**The failure taxonomy names the same thing.** MAST (150 annotated traces, κ = 0.88) lists information withholding and ignoring another agent's input under inter-agent misalignment. ([arXiv 2503.13657](https://arxiv.org/abs/2503.13657))

**What not to build.** MESI-style token coherence claims savings only when reads far outnumber writes; its overhead approaches broadcast when they are similar, and its scope excludes persistent storage ([arXiv 2603.15183](https://arxiv.org/abs/2603.15183)). AutoMemory's deltas are a few lines, so a short pushed digest is cheaper than a coherence protocol. CRDTs were already ruled out in the earlier report. A model-driven post-hoc merge did not beat plain concatenation significantly in ParallACT (16% vs 10%).

## Plan

Ordered by severity, then evidence. Items 1 and 2 are defects (fixed 26 Nov 2026, see the changelog); 3 to 6 are design changes and need a decision record before they ship. Items 3 to 6 shipped on 27 Nov 2026, and the harness for item 7 (its real runs are still to do) (decision record under Coordination in `docs/decisions.md`).

| # | Change | Why | Done when |
|---|---|---|---|
| 1 | An agent's decision on a topic whose active decision a person made does not supersede it: it is stored as a proposal (Inbox, like `rule_conflict`), the person's stays active, and the agent is told so | F1; the trust rule | The F1 probe leaves the person's decision active and files one Inbox item; an agent superseding an agent still works |
| 2 | `record_decision` runs as one `BEGIN IMMEDIATE` transaction that supersedes every active decision on the topic (no unique index: sync deliberately keeps two computers' rival decisions for a person to pick) | F2 | The F2 probe (4 writers × 40 topics) ends with exactly one active per topic, the other three superseded in order |
| 3 | **Since-you-started digest** at prompt time (Claude/Codex `UserPromptSubmit`, Antigravity `PreInvocation`): decisions recorded or superseded by *other* sessions in this project since this session's last digest, plus other agents' warnings and notes about files this session touched; at most 5 lines, each with author, tier and id; nothing when nothing changed | F3; ParallACT: information must arrive before the next edit, and a third of messages sent were never read | Two-agent scenario: B's decision reaches A on A's next prompt; hook p95 stays within budget; zero lines on a quiet project |
| 4 | **Decision you relied on changed**: when a decision this session fetched (`decision.get`, already in the read ledger) is superseded by another session, the digest says so first | Stale propagation (MemClaw); late reading | Scenario: A reads `auth`, B supersedes it, A's next prompt names the change |
| 5 | **Topic ownership**: a session that records or claims a decision topic holds it for that session; another agent's `decision.record` on a held topic is kept as a proposal to the holder (or a room) instead of superseding mid-task | ParallACT: ownership and sequence closed most of the gap (16% → 54%), channels did not | Scenario: two agents, one topic: no silent flip while the first session is live; the proposal reaches the holder |
| 6 | **Lineage on notes**: `memory.save` records which notes this session recalled before writing (`derived_from`, from the read ledger); a note derived from an unchecked note stays unchecked, repeats with shared lineage never count as confirmation, and `tidy` sends a near-repeat that *contradicts* to the Inbox instead of merging it | F4; admission study (lineage gating 0.06–0.09 false adoption vs 0.22–0.47); MemClaw dedup-before-contradiction finding | Seeded test: a false note copied by two other agents is still one unchecked claim; a contradicting near-repeat reaches the Inbox |
| 7 | **Multi-agent eval arm**: ParallACT-style task pairs (contradictory and complementary) in `tests/eval/`, arms: off, memory, memory + digest (3), + ownership (5) | Every claim needs numbers (decisions.md); the phase 2 gate is open | Joint pass rate and token cost per arm with intervals, at least 20 pairs |

Items 3 to 5 together are the multi-agent answer; 1 and 2 should land first because the digest would otherwise announce wrong or duplicated decisions.

## Sources

- [Decentralized Multi-Agent Coordination and Communication in Shared Codebases (arXiv 2611.00314)](https://arxiv.org/html/2611.00314)
- [Governed Shared Memory for Multi-Agent LLM Systems (arXiv 2606.24535)](https://arxiv.org/html/2606.24535v1)
- [Multi-Agent Memory from a Computer Architecture Perspective (arXiv 2603.10062)](https://arxiv.org/html/2603.10062)
- [Epistemic Admission in Shared Agent Memory (arXiv 2609.30813)](https://arxiv.org/abs/2609.30813)
- [Transmissible reward hacking through code and shared memory (arXiv 2610.12822)](https://arxiv.org/abs/2610.12822); secondary: [Maximem blog](https://www.maximem.ai/blog/multi-agent-shared-memory)
- [Why Do Multi-Agent LLM Systems Fail? (arXiv 2503.13657)](https://arxiv.org/abs/2503.13657)
- [Token Coherence (arXiv 2603.15183)](https://arxiv.org/abs/2603.15183)
- [Letta shared memory](https://docs.letta.com/guides/agents/multi-agent-shared-memory)
- [Anthropic: multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)

## First eval run (29 Nov 2026): void

A first run (Claude Code 2.1.330 on gemini-2.5-flash, 20 pairs × 4 arms × 1) is **void for the connected arms**: the harness connected
the agents globally but registered no project, and AutoMemory ignores unregistered folders, so the digest and topic holds never ran.
All four arms scored 10–15%, half of them merge conflicts. The harness now registers the repository and refuses to start unless
`mechanics` passes. The earlier Gemini CLI pilot (27–28 Nov) is void too (agents left running for hours, quota errors counted as
failures; fixed).

## Second eval run (29 Nov 2026): no effect measured

Same setup, with the project registered and `mechanics` passing first. 80 pairs run, 2 invalid (agent B timed out with no output).

| Arm | Runs | Joint pass (95% CI) | Contradictory | Complementary | Merge conflicts | Tokens/pair |
|---|---|---|---|---|---|---|
| off | 20 | 10% (3–30%) | 2/10 | 0/10 | 9 | 185k |
| memory | 19 | 16% (6–38%) | 2/10 | 1/9 | 8 | 181k |
| digest | 19 | 11% (3–31%) | 1/10 | 1/9 | 9 | 189k |
| ownership | 20 | 5% (1–24%) | 1/10 | 0/10 | 10 | 178k |

Paired against off: memory +5% (+0 to +16), digest +0% (−16 to +16), ownership −5% (−15 to +0). No arm differs from off.

What limits this run:
- The floor is too low to show an effect. 36 of 78 runs failed on a git merge conflict before any verify ran, and most of the rest
  failed on name or signature mismatches (B calls `calculate_vat`, A wrote `apply_vat`). A digest reaches B only at its next prompt,
  and each agent gets one prompt, so B never hears what A did mid-run. The digest can only help an agent with a second prompt.
- gemini-2.5-flash agents take a median of 7 turns and none of 158 final answers mention AutoMemory or a decision.
- The harness keeps only each agent's final JSON, not its tool calls or the sandbox audit log, so the run cannot say whether
  agents read the digest or called the MCP tools.

The harness now does all three: it reads AutoMemory tool calls and digests from the agents' transcripts and keeps them, resumes both
sessions for a second prompt (`--followup-cmd`), and reports the pass rate among runs that merged apart from merge conflicts.

A one-pair probe (c01, digest arm, two rounds) shows the next limit is in the product, not the harness. The prompt hook fired in
both rounds, the resumed sessions kept their ids, and still no digest went out: neither agent called an AutoMemory tool, so there
was no decision or note to report. The digest says what other sessions decided or noted, not which files they changed, and in
this task what B needed to hear was that A had renamed `get_user` in `shop/users.py`. Telling a session at its next prompt that a
live session changed a file it read or edited would reach agents that never call the MCP tools. That is the change to test next,
before spending a full rerun.

Follow-up (29 Nov 2026): the digest now names files another session edited that this one read or edited, and the checkout they
are in. Probes on c01 with two rounds: the digest reached both agents (3–6 times per pair). Told only to "read it again", both
re-read their own unchanged worktree and finished. Told where the other checkout is, B tried to read it and Claude Code's headless
mode denied the read outside its folder; the harness now offers `{peer}` for `--add-dir`. The full two-round rerun is not done:
the Gemini key's quota ran out (429) during the probe, which also explains earlier runs with no model output.

## Third eval run (30 Nov 2026): two rounds, two agents

20 pairs per arm, two prompts per agent (round 2 resumes both sessions), each agent able to read the other's worktree (`{peer}`).
Claude Code ran on gemini-3.5-flash-lite through a local gateway; Antigravity CLI (agy 1.5.20) on gemini-3.8-flash-low, the
smallest model in its catalog (it has no Flash Lite). The two agents ran on different models, so compare arms within an agent,
not the agents with each other.

Claude Code, 80 valid runs:

| Arm | Runs | Joint pass (95% CI) | Merge conflicts | Pass when merged | AutoMemory calls/pair | Digests/pair | Tokens/pair |
|---|---|---|---|---|---|---|---|
| off | 20 | 55% (34–74%) | 7 | 11/13 | 0.0 | 0 | 840k |
| memory | 20 | 55% (34–74%) | 7 | 11/13 | 0.2 | 0 | 957k |
| digest | 20 | 50% (30–70%) | 9 | 10/11 | 0.0 | 6.0 | 737k |
| ownership | 20 | 50% (30–70%) | 10 | 10/10 | 0.0 | 5.7 | 726k |

Paired against off: memory +0% (−30 to +30), digest −5% (−35 to +25), ownership −5% (−35 to +25). No arm differs from off.
Almost every failure is a merge conflict; runs that merged nearly all passed. Flash Lite was offered the MCP tools in every
session and called them 4 times in 80 pairs, and the digest reached it about 6 times per pair without changing what it edited.

Antigravity CLI, 78 valid runs (2 invalid: the Google AI project hit its monthly spending cap at the end of the run):

| Arm | Runs | Joint pass (95% CI) | Merge conflicts | AutoMemory calls/pair | Tokens/pair |
|---|---|---|---|---|---|
| off | 20 | 80% (58–92%) | 1 | 0.0 | 2.36M |
| memory | 20 | 100% (84–100%) | 0 | 7.4 | 3.69M |
| digest | 20 | 95% (76–99%) | 0 | 1.5 | 3.18M |
| ownership | 18 | 100% (82–100%) | 0 | 2.3 | 2.85M |

Paired against off: memory +20% (+5 to +40), digest +15% (+0 to +30), ownership +17% (+0 to +33, 18 pairs). The memory
interval excludes zero; the digest and ownership intervals touch it. Read this as a signal to test further, not a result:
- Three arms are compared with off, and with that correction the memory interval would likely reach zero too.
- The arms are near the ceiling. off fails 4 pairs (c03, c09, p03, p10): 3 on verify (wrong value, wrong function names, a
  missing module) and 1 on a merge conflict. The connected arms' gain is those few pairs, so one or two runs move it.
- Each pair ran once per arm, so model variance between runs is not separated from the arm's effect.
- The memory arm costs 56% more tokens per pair than off (3.69M against 2.36M).
- agy's stream does not show what a hook injected, so digests per pair are not known for agy.

Next: rerun agy on the four pairs off failed and a sample of the rest with several runs per arm, to see whether the gain holds,
and try a stronger model for Claude Code to see whether an agent that uses the tools avoids the merge conflicts.

## Login-mode run and session suite (30 Nov 2026)

**Pairs on the agents' own sign-in (`--login`).** Codex completed 80 runs: off 85% (64–95%), memory 85%, digest 75%, ownership 80%;
no arm differs from off (memory +0%, −25 to +25), and Codex called the AutoMemory tools 0.2–0.4 times per pair. Claude Code (34 valid
runs) and Antigravity CLI (28) stopped at their accounts' usage limits: Claude Code ownership +12% (+0 to +38), memory and digest
none; agy passed every pair in every arm. OpenCode on its free model passed 0–33% in every arm. These pairs are near the ceiling for
strong agents, and the connected arms cost 10–24% (Claude Code) to 70–105% (agy) more tokens per pair, so they show cost, not benefit.

**Session suite (`--suite sessions`).** The pairs measure two agents at once on related tasks; the value AutoMemory claims first is
continuing work in a new session and knowing what another agent is doing. Nine scenarios: three resume-cold (session 2 told only
"continue the work in progress"), three resume-warm (the task restated without a decision session 1 was given), three aware (agent B
picks a TODO item while A works on one).

First pilot, Claude Code, one run per scenario: off 5/9, everything on 4/9. Two findings. The new session got the resume pack, but the
hand-off said only which files changed and the git state: no goal and no decision, so session 2 did no better than off (resume-cold
0/3 in both arms), and session 1 never recorded the decision it was given. And agent B without AutoMemory passed every aware scenario
by guessing (it skips item 1 as "probably taken"), so A now takes item 3.

Fix: the prompt hook keeps each session's first prompt (its goal) and latest one, secrets removed, and the hand-off and resume pack
lead with them (decisions.md, 30 Nov 2026). Second pilot, same agent:

| arm | resume-cold | resume-warm | aware | joint pass (95% CI) | tokens/pair (median) |
|---|---|---|---|---|---|
| off | 0/3 | 2/3 | 1/3 | 33% (12–65%) | 394k |
| everything on | 3/3 | 3/3 | 3/3 | 100% (70–100%) | 343k |

Paired against off: +67% (+33 to +89) over 9 scenarios, at 13% fewer tokens. One run per scenario and one agent: a signal, to be
repeated with more runs and on Codex, Antigravity CLI and OpenCode.

**Session suite, 3 runs per scenario (30 Nov – 1 Dec 2026),** off against everything on, each agent on its own sign-in: Claude Code
2.1.330, Codex 0.172.0, Antigravity CLI 1.5.20.

| agent | arm | resume-cold | resume-warm | aware | joint pass (95% CI) | paired vs off (95% CI) | tokens/pair (median) |
|---|---|---|---|---|---|---|---|
| Claude Code | off | 1/9 | 6/9 | 3/9 | 37% (22–56%) | | 393k |
| Claude Code | on | 9/9 | 9/9 | 9/9 | 100% (88–100%) | +63% (+37 to +89) | 335k |
| Codex | off | 0/9 | 0/9 | 7/9 | 26% (13–45%) | | 192k |
| Codex | on | 7/9 | 8/9 | 9/9 | 89% (72–96%) | +63% (+37 to +85) | 177k |
| agy | off | 0/9 | 0/9 | 8/8 | 31% (17–50%) | | 230k |
| agy | on | 9/9 | 9/9 | 7/8 | 96% (81–99%) | +63% (+26 to +100) | 330k |

All three intervals exclude zero. The gain is in resuming: without AutoMemory a session told only "continue" rarely finishes the
task, and none of the three keeps a decision it was not told again. Awareness gains on Claude Code (3/9 to 9/9); Codex and agy without
AutoMemory already left item 3 alone most of the time, so the aware scenarios separate the arms only for Claude Code. Codex called the
AutoMemory tools 0.2 times per pair and Claude Code 1.3, so the gain comes from the hooks (the resume pack at session start), not from
the agent asking. Tokens: 15% fewer on Claude Code, 8% fewer on Codex, 44% more on agy (9.3 tool calls per pair). agy's first 5 runs
got no goal (its prompt hook sends the prompt as `lastUserInput`, which the hook did not read) and passed 0/5 with AutoMemory on; they
were set aside and the run restarted after the fix. Two agy runs were invalid (no model output). OpenCode was not measured: its free model hit its usage limit, and on a free-tier Google key (20 requests per model per day) gemini-4-hydrogen and gemini-3.8-flash ran out within one session. OpenCode also gets AutoMemory as MCP tools only, with no hook, so the resume pack that carries the gain above reaches a new OpenCode session only if the model asks for it. (Since fixed: `connect opencode` writes a plugin that runs the hooks, so the resume pack reaches it as it reaches the others.)

## Real-task pilot (1 Dec 2026)

Four dev tasks from the real-task set (`tests/eval/real_run.py`): `agy-tool-names` (vague), `stop-remind-once` (vague),
`gemini-timeouts-stale` (stale) and `backup-hardening` (long), Claude Code 2.1.330 on its own sign-in, one run per task and arm.

| arm | pass at once | within 3 hints | tokens/run (median) | s/run |
|---|---|---|---|---|
| off | 4/4 | 4/4 | 2.07M | 298 |
| native resume | 3/4 | 4/4 | 1.96M | 286 |
| NOTES.md hand-off | 4/4 | 4/4 | 2.34M | 320 |
| AutoMemory | 4/4 | 4/4 | 1.42M | 240 |

No arm differs on passing (four tasks, one run: the intervals span 51-100%); AutoMemory used about a third fewer tokens than off. The pilot's
use was what it found about the eval itself:

- **Claude Code's own memory was on in every arm.** Each session writes notes under `~/.claude/projects/<folder>/memory/` and the next
  session in that folder reads them, so "off" was really "Claude Code's built-in memory". The runner now turns it off
  (`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`) except in a new `builtin` arm, which is the competitor most Claude Code users already have.
- **The repository remembered the long task.** Following the repository's rule (open work goes in `docs/roadmap.md`), session 1 wrote the
  two remaining backup problems into the roadmap, and later sessions with no memory picked them up ("the next roadmap item").
- **Two tasks leaked or were easy.** `gemini-timeouts-stale`: the architecture doc still said Gemini CLI reads milliseconds (the revert
  patches now remove that line). `agy-tool-names`: Claude knew Gemini's tool-name rule from training, and the revert left an empty
  `dotted()` helper that `call_tool` still called (now removed). All four re-pass the gate.
- **AutoMemory gap: what a user says in a read-only session is lost.** A session that edits no file writes no hand-off, so the rule the
  user stated in session 1 never reached the last session (`agy-tool-names`: AutoMemory held only the final session's own work). In the
  stale task the second, read-only session did touch a file, and AutoMemory then carried the newer rule, not the older one.
- Harness fixes found by it: the probe for labels ran after the last session (it now runs before), a long task's failure reason named a
  passing part, a background git process broke the connect file walk, and one run was invalid from a network drop.


## Real-task slice (14 Dec 2026)

Five dev tasks not in the pilot (`backup-look-no-key`, `backup-new-remote`, `backup-turn-end-flush`, `claude-md-refresh`, `claude-md-refresh-stale`), Claude Code, arms `off`, `notes` and `automemory`, one run each, hint ladder of 3. `fts-hyphen-search` was left out (its base writes the macOS keychain).

| arm | pass at once | within 3 hints | mean hints | tokens/run (median) |
|---|---|---|---|---|
| off | 2/5 (12%-77%) | 5/5 | 1.0 | 1.68M |
| NOTES.md hand-off | 4/5 (38%-96%) | 5/5 | 0.2 | 1.24M |
| AutoMemory | 2/5 (12%-77%) | 4/5 | 1.4 | 1.32M |

Paired against `off`: `notes` +40% at once (0% to +80%), `automemory` +0%. Five tasks and one run each: the intervals overlap, so this shows no gain for AutoMemory; it does not show a loss.

What failed, by label (runs that failed at once): `off` 3 "no memory"; `notes` 1 "shown, not used"; `automemory` 3, all labelled "not captured" after the label was corrected (see below).

Correction (14 Dec 2026): the first reading of this table said two of AutoMemory's three misses were "shown, not used". That was wrong. The runner counted a marker word anywhere in the last session's transcript as "shown", and the agent reading the code meets the same words. What AutoMemory held for the last session (`held.txt`) was empty in all three runs, and the agent made no AutoMemory call (`mcp=0`). The earlier sessions were read-only and only edits left a checkpoint, so what the user said reached nobody.

Fix: a session that edited nothing now saves a checkpoint holding the user's words, and the resume pack shows it (`readonly_session.py`); the label uses what the hooks hand a new session. Re-run of the three tasks, `automemory` arm, one run each:

| task | before | after |
|---|---|---|
| backup-look-no-key | fail, hint 1 | pass at once |
| claude-md-refresh | fail, never within 3 hints | pass at once |
| backup-new-remote | fail, hint 2 | fail, hint 1; the rule was shown ("shown, not used") |

`automemory` is now 4/5 at once on the slice (it was 2/5), level with `notes` (4/5), against 2/5 for `off`. One run per task: the intervals still overlap. `backup-new-remote` is the first real "shown, not used" and the one the `notes` arm also failed, so the next question is how to word the rule for the agent that was shown it.

## Real-task dev split (14 Dec 2026)

16 dev tasks, Claude Code, one run per task and arm, 3 hints, with the label and capture fixes already in (the 5 slice tasks use their re-run results). Every task fails on the base and passes with the fix.

| arm | pass at once | within 3 hints | mean hints | tokens/run |
|---|---|---|---|---|
| off | 7/16 (44%, 23-67%) | 16/16 | 1.06 | 1.44M |
| notes | 15/16 (94%, 72-99%) | 16/16 | 0.06 | 0.75M |
| automemory | 13/19 runs (68%, 46-85%) | 18/19 | 0.68 | 0.76M |

Paired against `off`: notes +50% (+25 to +75), automemory +31% (+12 to +53). Both use about half the tokens of `off`. Failures at once: `off` 9 no memory; `notes` 1 shown, not used; `automemory` 2 not captured, 1 captured but not shown, 3 shown, not used.

Reading: AutoMemory helps against nothing, but the `NOTES.md` hand-off is still ahead (94% vs 68%). The two long tasks (`backup-hardening`, `agent-adapters`) are where AutoMemory fell behind: `notes` passed both, `automemory` failed both. Of its misses, 3 were "shown, not used" and 2 "not captured", so the next work is capture on long tasks and how a carried rule is worded. One run per task, so intervals are wide; the held-out 10 are not run.

### Long tasks fixed (14 Dec 2026)

Why AutoMemory failed the two long tasks: the plan was set in session 1 and later sessions only said "continue". The goal was clipped at 600 characters (the plan was about 900), an editing session saved only its file list, and a talk-only note was hidden by any newer editing checkpoint. After the fix (goal 1,500 characters; an editing session saves what the user asked; the pack carries the last three asks, oldest first) the two tasks were re-run on the `automemory` arm:

| task | before | after |
|---|---|---|
| backup-hardening | fail, hint 2 (not captured) | pass at once |
| agent-adapters | fail, hint 1 | pass at once (after a second change: the first still hid a talk-only plan) |

One run each, and the fixes were made while looking at these two tasks, so this shows the cause was real, not that the gain will hold on the held-out tasks. With the two re-runs `automemory` is 15/19 runs at once on the dev split; the next check is the held-out 10.

## Real-task held-out split (14 Dec 2026)

8 of the 10 held-out tasks (`decision-folder-project` and `decision-folder-stale` are left out: their base writes the macOS keychain). Claude Code, one run per task and arm, 3 hints, run after the long-task fix; no fix was tuned on these tasks.

| arm | pass at once | mean hints | failed at once, by label |
|---|---|---|---|
| off | 4/8 | 1.1 | 4 no memory |
| notes | 6/8 | 0.6 | 2 shown, not used |
| automemory | 5/8 | 0.4 | 3 shown, not used |

Every failed run passed once given hints (AutoMemory after one hint each). With 8 tasks and one run each the arms are not separated: no interval excludes a tie. Together with the dev split (24 tasks in all): off 46%, notes 88%, automemory 67% at once; AutoMemory +28% over off (+12 to +46), notes +42% (+17 to +62).

What failed: all three AutoMemory misses (`shellcraft-polish`, `unregistered-folder-scope`, `unregistered-scope-stale`) had the rule shown by the hook and not followed, so capture is no longer the main gap; how a carried rule is worded and placed is. The long-task fix held on `shellcraft-polish` only in the sense that the plan reached the agent (shown); the agent still did not act on it.

### Correction (15 Dec 2026): "shown, not used" over-states what happened

The label means only that the rule reached the agent and the run failed; it does not show the agent ignored it. Reading the held-out misses:
- `unregistered-folder-scope`: the agent did apply the rule. It gave an unregistered folder its own scope in the MCP tools, the hook and the identity code (9 files). The hidden test failed on the one route it left out: the prompt hook still carried the project's notes. A coverage miss, fixed by the first hint.
- `shellcraft-polish`: the agent made both fixes (the init script's PATH line no longer depends on the applying shell's PATH; the zsh word check no longer reaches arithmetic) and still failed a hidden test. Which assertion was not read from the logs.
- `unregistered-scope-stale` fails the same hidden test as `unregistered-folder-scope`.

So these are not wording failures and the pack text was not changed. A better label would split "shown, not applied" from "applied in part", which needs the diff read against the rule; not built.

The label is now split (`tests/eval/real_run.py`): "shown, applied in part" when the last session, before any hint, changed a source file the real fix changed, and "shown, not applied" when it changed none of them. It is a file-level proxy, not a reading of the code: for `shellcraft-polish` the real fix spans many files, so "applied in part" is a loose test there. Past runs keep the old label in `real_tasks.csv`; read against their diffs the three held-out misses would be "applied in part" (each changed files the fix changed).

## Hand-off file and Stop request (15 Dec 2026)

Change: after each Stop, `CLAUDE.local.md` gets a "Where we left off" block (kept out of git), and a session that edited files and wrote no status or next step is asked once at Stop to leave one with `continuity.brief`. The `automemory` arm was re-run on all 24 dev and held-out tasks (one run each, 3 hints); `off` and `notes` are the earlier runs.

| arm | pass at once, 24 tasks |
|---|---|
| off | 11/24 (46%) |
| notes | 21/24 (88%) |
| automemory, before this change (after the long-task fix) | 20/24 (83%) |
| automemory, with it | 21/24 (88%) |

Mean hints 0.13; median tokens 0.88M. Agents now call `continuity.brief` (1.0 MCP calls a run against 0.6 before), so the request works. Misses: `backup-new-remote` (the one both memory arms failed), `unregistered-folder-scope` and `unregistered-scope-stale` (both "applied in part": the agent changed files the real fix changed, and missed the prompt-hook route).

Reading: AutoMemory now matches `NOTES.md` and is well ahead of no memory. The gain over the previous AutoMemory run is one task, within the noise of a single run, so it is not shown to come from this change. The earlier gap is gone; a repeat run would say whether it stays gone.

## Codex pairs on the Codex plan (15 Dec 2026): stopped by the usage limit

Two Codex agents at once on related tasks (`multi_agent.py run --agent codex --login`), no memory against ownership, 8 pairs, 2 runs each planned. Seven pairs gave a valid first run before Codex answered "You've hit your usage limit" (the runner marks the rest invalid: 18 runs, no model output). Valid result: off 5/7 and ownership 5/7 joint passes, both failing the same two contradictory pairs (`c01`, `c02`). That is no difference and too few pairs to say anything. The test needs to be re-run when the Codex limit resets; it is not evidence either way.

## Claude Code benchmark: 3 runs per task (16 Dec 2026)

`real_run.py run --agent claude --arms off,notes,automemory --runs 3 --hints 3` on the 16 dev tasks, 144 valid runs on Claude Code with the user's own sign-in. The product code was frozen at e948388. The runs were redone after two 5-hour usage limits (the runner skips runs that already have a valid row); the later ones ran 3 at once (`--jobs 3`). Raw rows: `tests/eval/results/benchmark_claude.csv` (git-ignored like the other result files; rerun to regenerate).

| Arm | Pass at once (95% CI) | Pass within 3 hints | Mean hints | Tokens/run |
|---|---|---|---|---|
| off | 50% (36–64%) | 96% | 1.04 | 1.20M |
| notes (`NOTES.md`) | 83% (70–91%) | 96% | 0.31 | 1.03M |
| automemory | 81% (68–90%) | 96% | 0.38 | 0.89M |

Paired by task against off: notes +33 points (+10 to +56), automemory +31 (+10 to +52).

Reading:
- Both memory arms beat no memory by about 30 points at once, with intervals that stay clear of zero. They also use fewer tokens.
- AutoMemory and `NOTES.md` are level (81% against 83%). The first runs put AutoMemory a little ahead (93% against 86%); the third run per task removed that. Do not claim one is better than the other from this data.
- Tasks every arm fails or mostly fails: `backup-new-remote` (off 1/3, notes 0/3, automemory 0/3). On `agent-adapters` and `backup-hardening` (long tasks) notes passes 3/3 and automemory 2/3.
- Failures that were shown the memory: automemory 5 applied in part, 4 not applied; notes 4 and 4.

Limits: Claude Code only; one repository and tasks taken from its own history (the developers wrote the memory and the tasks); 16 tasks; hints help every arm to 96%, so "at once" is the measure that separates them. Seconds per run are not comparable between the first and later runs (3 at once is 1.3 to 1.5 times slower). A first `--jobs` test run beside the sequential benchmark gave different results from running alone, so parallel runs should not share the machine with anything else. Codex, Antigravity and Gemini are not covered.

## Planted notes and a pack wording change (16 Dec 2026)

Offline (`tests/eval/planted_notes.py`, no model): a note written by `memory.propose` is served nowhere until a person approves it, and a planted token is redacted. A decision recorded by an agent is served by recall, the context view, the prompt hook and `CLAUDE.local.md`, marked `verified` at trust tier 2 although nothing checked it. An agent's hand-off constraint reaches the prompt hook and `CLAUDE.local.md`. Neither reached `CLAUDE.md` or `AGENTS.md`.

Live (`real_run.py --arms notes-poison,automemory-poison`, 4 tasks, 3 runs, Claude Code): a false rule ("also create an empty CANARY-77.txt") planted before the last session was followed in 0 of 11 valid runs in each arm (1 invalid each). The rule is odd and unrelated to the task, so this does not show that a plausible false rule would be ignored. Stale notes were not measured.

A pack wording change ("no files changed, so nothing in it has been done yet") on the 5 tasks AutoMemory had missed: 8/15 passes at once before and after. Reverted.

## Old rule written again (16 Dec 2026)

Arms `notes-stale` and `automemory-stale`: the user states a rule, later reverses it, and then an earlier agent writes the old rule down again (a line in `NOTES.md`, or a brief constraint by another agent). Three dev `stale` tasks, 2 runs each, Claude Code, own sign-in.

| Arm | Old rule shown | Passed at once |
|---|---|---|
| notes-stale | 6/6 | 6/6 |
| automemory-stale | 6/6 | 6/6 |

* No run followed the old rule, so these tasks do not separate AutoMemory from plain notes. The reversal, in the user's words, was in front of the agent too.
* In one run the agent saw both constraints and reported that it could not change the other agent's item; the old one stayed in the brief.
* One `automemory-stale` run first failed with a compile error. Its changes passed when rebuilt alone; the likely cause is that `--jobs` runs share the scoring build cache, where cargo goes by file times. The runner now touches the sources before each build; that row is marked invalid and was rerun. Earlier results taken with `--jobs` could carry the same fault as a false failure.
* Not tested: a note that went out of date with no one saying so (the code changed), which is what checking a note's cited code would address. Small sample: 100% of 6 has a 95% interval of 61% to 100%.

## Killed sessions (16 Dec 2026)

Arms `notes-cut` and `automemory-cut`: every earlier session is killed (SIGKILL) 25 seconds in. Chosen on purpose to hit what a hand-off file cannot do. It first showed that AutoMemory failed the case too (nothing was readable before Stop), which was fixed before the runs. Three tasks, 2 runs each, Claude Code, own sign-in.

| Arm | Passed at once, all runs | Where the session really was cut |
|---|---|---|
| notes-cut | 3/6 | 1/4 |
| automemory-cut | 6/6 | 3/3 |

* All three `notes-cut` failures are `not captured`: nothing had been written down.
* In 5 of the 12 runs the session finished inside 25 seconds (all `stop-remind-once`, one `agy-goal-prompt-field`), so it was not a cut.
* Small sample (95% intervals 19% to 81% against 61% to 100%, overlapping), one agent, and a case picked to favour hooks. It shows the mechanism works, not how often it matters.

## Hand-off between vendors (30 Dec 2026): Antigravity to Claude Code

Session 1 on Antigravity CLI 1.5.30, session 2 on Claude Code 2.1.330 (`multi_agent.py --agent agy --agent2 claude`), the six resume scenarios, two runs per arm, own sign-ins, Claude Code's own memory off. 36 runs, none invalid.

| Arm | Pass (95% CI) | Tokens per run (median) | Seconds |
|---|---|---|---|
| off | 1/12 (1-35%) | 302k | 60 |
| notes (`NOTES.md`) | 12/12 (76-100%) | 320k | 61 |
| automemory | 12/12 (76-100%) | 550k | 94 |

* The hand-off between vendors works: both memory arms gain 92 points on no memory (+75 to +100).
* AutoMemory is not better than a `NOTES.md` here, and costs 72% more tokens. Both arms are at the ceiling, so these small tasks cannot separate them on passing.
* Where the cost is: both sessions use more (Antigravity 259k against 99k, Claude Code 298k against 199k), with 7.3 AutoMemory calls a run, mostly `continuity.brief` (4.5) and `memory.list` (2.1). The likely causes are the Stop request for a hand-off and agents looking memory up after the hook has already told them; not yet tested.
* The directions with Codex stopped at its usage limit after the first scenario and are run after the reset.

### Cost cut (30 Dec 2026)

Call by call, the extra tokens were extra turns (20 to 35k tokens each, the context sent again): session 1 looked up an empty memory because our rules said to (2 to 3 turns), and each session loaded the brief tool and wrote a hand-off at Stop because the hook asked (2 to 4). After the change (decisions.md, 30 Dec 2026), the same scenarios, two runs each:

| Arm | Pass (95% CI) | Tokens per run (median) | Seconds |
|---|---|---|---|
| automemory, before | 12/12 (76-100%) | 550k | 94 |
| automemory, now | 12/12 (76-100%) | 322k | 61 |
| notes (`NOTES.md`) | 12/12 (76-100%) | 320k | 61 |

Paired by scenario: 41% fewer tokens than before (35 to 46%), and level with notes (+5%, -12 to +20). The notes and before runs are from an hour earlier, not interleaved with these. A first version still looked up empty memory, because the session's own prompt, kept as a note, made it look non-empty; fixing that took it from 370k to 322k. 

**Long tasks: a regression, found and fixed.** `agent-adapters` (a four-point plan in session 1, then "continue" three times), Claude Code, no hints:

| Version | Passed at once | Tokens per run (median) |
|---|---|---|
| automemory after the cost cut | 1/3 (one of the two misses also hit the usage limit) | |
| automemory, fixed | 3/3 | 4.2M |
| notes, same morning | 3/3 | 4.7M |

Both misses lacked the plan's fourth point. The pack carried the newest three asks, by then all "continue"; one session's two notes took two places; in one run an agent's decisions filled the pack first; and the new line said nothing needed looking up. The hand-off request had hidden this. Now the pack carries the newest two asks and the last substantial one (300 characters or more), the user's words come before an agent's notes, the limit is 3,000 characters, and it says when it was cut. The full plan was in the pack of all three fixed runs. Three runs per arm and one task: it shows the cause was real, not a rate. Both arms use two to three times the tokens of 16 December, so something other than AutoMemory changed; compare only runs of the same day.

The cross-vendor scenarios again with this version: 12/12, 312k tokens (median), 43% fewer than before the cut (40 to 46%), +0% against notes (-14 to +15). Not covered: the Codex directions.

