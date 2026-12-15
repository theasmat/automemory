#!/usr/bin/env bash
# Runs every automated test. From the repo root:  tests/run_all.sh [--quick]
#   --quick   skip the release build, the latency run and the CodeIntel smoke test
# Environment: AUTOMEMORY_BIN to test a specific binary; AUTOMEMORY_CBM_BIN for the engine.
set -u
cd "$(dirname "$0")/.."
QUICK=0; [ "${1:-}" = "--quick" ] && QUICK=1
FAILED=()

run() {  # run <label> <command...>
  local label="$1"; shift
  echo; echo "━━ $label"
  if "$@"; then echo "   ✓ $label"; else echo "   ✗ $label"; FAILED+=("$label"); fi
}

if [ "$QUICK" = 0 ] && [ -z "${AUTOMEMORY_BIN:-}" ]; then
  run "build release binary" cargo build --release -q
fi
[ -z "${AUTOMEMORY_BIN:-}" ] && { [ -x target/release/automemory ] && export AUTOMEMORY_BIN="$PWD/target/release/automemory" || export AUTOMEMORY_BIN="$PWD/target/debug/automemory"; }
echo "binary under test: $AUTOMEMORY_BIN"

run "rust unit + integration tests"   cargo test --workspace
run "agent hook contract"             python3 tests/contract/run.py
run "guardrail table"                 python3 tests/guardrails/run.py
run "Tracewise companion (nested hook)" python3 tests/scenarios/companion.py
run "Tracewise companion command"     python3 tests/scenarios/companion_setup.py
run "file changes in the dashboard API" python3 tests/scenarios/changes.py
run "git backup (setup, restore, status)" python3 tests/scenarios/git_backup.py
run "automatic backup flush" python3 tests/scenarios/backup_flush.py
run "git-ignored skill through the git backup" python3 tests/scenarios/skill_backup.py
run "unregistered folder isolation"      python3 tests/scenarios/unregistered_folder.py
run "long task across two agents"   python3 tests/scenarios/long_task.py
run "since your last prompt digest"  python3 tests/scenarios/since_last_prompt.py
run "decision topic ownership"       python3 tests/scenarios/topic_hold.py
run "reset all data"                python3 tests/scenarios/reset.py
run "agent name from process chain" python3 tests/scenarios/agent_name.py
run "nightly tidy"                  python3 tests/scenarios/tidy.py
run "session lifecycle"               python3 tests/scenarios/session_lifecycle.py
run "read-only session"                python3 tests/scenarios/readonly_session.py
run "hand-off file and nudge"         python3 tests/scenarios/handoff_file.py
run "two machines (git vault)"        python3 tests/scenarios/two_machines.py
run "embeddings modes"                python3 tests/scenarios/embeddings_modes.py
run "optional LLM helper"             python3 tests/scenarios/llm_helper.py
run "native embedding adapters"       python3 tests/scenarios/embeddings_native.py
run "agent matrix"                    python3 tests/scenarios/agents_matrix.py
run "planning room (two agents + human)" python3 tests/scenarios/planning_room.py
run "planning room edge cases"        python3 tests/scenarios/room_edges.py
run "room CLI"                        python3 tests/scenarios/room_cli.py
run "stale MCP servers (doctor)"      python3 tests/scenarios/stale_mcp.py
run "continuity brief"                python3 tests/scenarios/continuity.py
run "continuity chat history"         python3 tests/scenarios/continuity_history.py
run "continuity dashboard"            python3 tests/scenarios/continuity_dashboard.py
run "continuity triggers + history sync" python3 tests/scenarios/continuity_triggers.py
run "continuity eval (golden chats)"   python3 tests/eval/continuity_eval.py
run "project library"                  python3 tests/scenarios/library.py
run "duplicate records (prune)"        python3 tests/scenarios/prune.py
run "agent identity"                   python3 tests/scenarios/agent_identity.py
run "mcp self-restart"                 python3 tests/scenarios/mcp_restart.py
run "session checkpoint + unused notes" python3 tests/scenarios/checkpoint.py
run "two-agent demo (Claude Code + Antigravity)" python3 tests/scenarios/two_agent_demo.py
run "project library sync"             python3 tests/scenarios/library_sync.py
run "library dashboard"                python3 tests/scenarios/library_dashboard.py
run "guideline refresh on connect"    python3 tests/scenarios/guidelines_refresh.py
run "hook recording"                  python3 tests/scenarios/hook_record.py
run "hook fuzz (garbage in)"          python3 tests/scenarios/hook_fuzz.py
run "self-update"                     python3 tests/scenarios/update.py
run "backup and restore"              python3 tests/scenarios/backup.py
run "shared instruction files"        python3 tests/scenarios/rules_export.py
run "registration + hook robustness"  python3 tests/scenarios/registration.py
run "human password gate"             python3 tests/scenarios/human_gate.py
run "dashboard API"                   python3 tests/scenarios/dashboard.py
run "onboarding checklist"            python3 tests/scenarios/onboarding.py
run "guided tour and demo"            python3 tests/scenarios/tour.py
run "dashboard pages in a browser"    "$( [ -x tests/ui/.venv/bin/python ] && echo tests/ui/.venv/bin/python || echo python3 )" tests/ui/smoke.py
run "dashboard UI contrast"           python3 tests/ui/contrast.py
run "eval harness maths"              python3 tests/eval/run_eval.py selftest
run "multi-agent eval pairs + maths"  python3 tests/eval/multi_agent.py selftest
run "multi-agent eval arm mechanics"  python3 tests/eval/multi_agent.py mechanics
if [ "$QUICK" = 0 ]; then
  run "CodeIntel smoke (real engine)" python3 tests/codeintel/smoke.py
  run "hook latency"                  python3 tests/perf/hook_p95.py 200 50
  run "size and recall gates"         python3 tests/perf/gates.py
fi
if [ -d workers/sync-gateway/node_modules ]; then
  run "sync-gateway webhook tests"    bash -c 'cd workers/sync-gateway && npx vitest run test/webhook.test.ts'
else
  echo; echo "━━ sync-gateway webhook tests: skipped (run: cd workers/sync-gateway && pnpm install)"
fi

echo
if [ ${#FAILED[@]} -eq 0 ]; then echo "ALL AUTOMATED TESTS PASSED"; echo "Still manual: tests/manual/LIVE_CHECKLIST.md, and the eval runs in tests/eval/"; exit 0; fi
echo "FAILED: ${FAILED[*]}"; exit 1
