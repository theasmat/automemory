// AutoMemory for OpenCode, written by `automemory connect opencode` (removed by `automemory disconnect opencode`).
// Runs `automemory hook --agent opencode` the way Claude Code and Codex hooks do, and adds what it returns
// (the resume pack, notes, files others hold) to the user's message. Fails open: any error leaves OpenCode alone.
import { spawn } from "node:child_process"

const EXE = __AUTOMEMORY_EXE__

// OpenCode tool names and argument keys, as hook.rs knows them from Claude Code.
const TOOLS = { bash: "Bash", read: "Read", write: "Write", edit: "Edit", multiedit: "MultiEdit", patch: "apply_patch", apply_patch: "apply_patch", grep: "Grep", glob: "Glob", list: "list_dir" }
const toolInput = (args) => {
  const a = { ...(args ?? {}) }
  if (a.filePath !== undefined && a.file_path === undefined) a.file_path = a.filePath
  return a
}

// Not exported: OpenCode calls every exported function as a plugin.
function hook(event, payload, exe) {
  return new Promise((resolve) => {
    let out = ""
    let child
    try {
      child = spawn(exe, ["hook", "--agent", "opencode", "--event", event, "--project", "auto"], { stdio: ["pipe", "pipe", "ignore"] })
    } catch {
      return resolve({})
    }
    const timer = setTimeout(() => child.kill(), 5000)
    child.on("error", () => resolve({}))
    child.stdout.on("data", (d) => (out += d))
    child.on("close", () => {
      clearTimeout(timer)
      try {
        resolve(JSON.parse(out.trim().split("\n").pop() || "{}"))
      } catch {
        resolve({})
      }
    })
    child.stdin.on("error", () => {})
    child.stdin.end(JSON.stringify(payload))
  })
}

const contextOf = (r) => r?.hookSpecificOutput?.additionalContext ?? r?.additionalContext ?? r?.nudge ?? ""

// Part ids sort by time; ours comes after the user's text.
const partId = () =>
  "prt_" + (Date.now() * 0x1000).toString(16).padStart(12, "0").slice(-12) +
  Array.from({ length: 14 }, () => "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"[Math.floor(Math.random() * 62)]).join("")

export const AutoMemory = async ({ directory }, options) => {
  const exe = options?.exe ?? EXE
  const base = (sessionID, name) => ({ session_id: sessionID, cwd: directory, hook_event_name: name })
  // Subagent sessions get no pack, as with Claude Code's subagents.
  const children = new Set()
  return {
    event: async ({ event }) => {
      const p = event?.properties ?? {}
      if (event?.type === "session.created") {
        if (p.info?.parentID) return void children.add(p.info.id)
        await hook("boot", base(p.info?.id, "SessionStart"), exe)
      } else if (event?.type === "session.idle" && !children.has(p.sessionID)) {
        await hook("stop", base(p.sessionID, "Stop"), exe)
      }
    },
    "chat.message": async (input, output) => {
      if (children.has(input.sessionID)) return
      const prompt = (output.parts ?? []).filter((x) => x.type === "text" && !x.synthetic).map((x) => x.text).join("\n")
      const text = contextOf(await hook("prompt", { ...base(input.sessionID, "UserPromptSubmit"), prompt }, exe))
      if (!text) return
      output.parts.push({ id: partId(), sessionID: input.sessionID, messageID: output.message?.id ?? input.messageID, type: "text", synthetic: true, text: `[AutoMemory] ${text}` })
    },
    "tool.execute.before": async (input, output) => {
      const r = await hook("pre-tool", { ...base(input.sessionID, "PreToolUse"), tool_name: TOOLS[input.tool] ?? input.tool, tool_input: toolInput(output.args), tool_use_id: input.callID }, exe)
      // OpenCode cannot pause for a human here, so "ask" blocks too; the reason tells the model to hand it to the user.
      if (r.decision === "deny" || r.decision === "ask") {
        throw new Error(`[AutoMemory] ${r.decision === "ask" ? "Needs the user's confirmation; ask them to run it" : "Blocked"}: ${r.reason ?? "guardrail"}`)
      }
    },
    "tool.execute.after": async (input, output) => {
      await hook("post-tool", { ...base(input.sessionID, "PostToolUse"), tool_name: TOOLS[input.tool] ?? input.tool, tool_input: toolInput(input.args), tool_response: output?.output, tool_use_id: input.callID }, exe)
    },
    // A compaction can drop the pack; the next prompt hands it over again.
    "experimental.session.compacting": async (input) => {
      await hook("pre-compact", base(input.sessionID, "PreCompact"), exe)
    },
  }
}
