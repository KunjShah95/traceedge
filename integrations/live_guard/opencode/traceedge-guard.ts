// TraceEdge WriteGuard plugin for OpenCode (v2 primary, v1 compatible).
//
// Forwards every tool call to the shared Python core
// (integrations/live_guard/guard_hook.py --harness opencode) over a
// stdin/stdout JSON contract:
//
//   stdin : {session_id, harness:"opencode", hook_event,
//            prompt?, tool_name?, tool_input?, tool_response?}
//   stdout: {allowed, blocked, tool, event, reason,
//            untrusted_identifiers, provenance, harness, session_id}
//   exit  : 0 allow, 2 block (reason also on stderr)
//
// Blocking: a "blocked" verdict (or a core failure on a write-classified
// tool) THROWS from tool.execute.before / execute.before, which stops the
// tool before it runs. Reads and observation events never throw.
//
// Environment:
//   TRACEEDGE_GUARD_PYTHON   python executable (default: "python" on
//                            Windows, "python3" elsewhere)
//   TRACEEDGE_GUARD_HOOK     path to guard_hook.py (default: guard_hook.py
//                            next to this plugin file, else
//                            ../guard_hook.py relative to this file - i.e.
//                            the in-repo layout integrations/live_guard/
//                            opencode/traceedge-guard.ts)
//   TRACEEDGE_GUARD_STATE / TRACEEDGE_GUARD_PROVENANCE /
//   TRACEEDGE_GUARD_TRUST_USER_NAMED ... inherited by the core process.
//
// OpenCode 1.x note: `import { Plugin } from "@opencode/plugin"` is the v2
// runtime module. On a 1.x-only install change the import to
// "@opencode-ai/plugin" and keep only the `server()` export below.

import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"
import { existsSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

// Keep in sync with adapters.py (_OPENCODE_WRITE). Only used when the core
// process itself fails (spawn error / unparseable reply): fail closed.
const WRITE_TOOLS = new Set(["write", "edit", "bash", "apply_patch", "patch"])

function pythonExe(): string {
  const fromEnv = process.env.TRACEEDGE_GUARD_PYTHON
  if (fromEnv) return fromEnv
  if (process.platform === "win32") {
    // Never trust bare "python" on Windows: PATH resolves to whichever
    // project .venv shim happens to be first, which varies per terminal
    // (this caused repeated spurious .venv shim invocations). Prefer a
    // fixed system interpreter when present.
    const systemPython = "C:\\Python313\\python.exe"
    if (existsSync(systemPython)) return systemPython
    return "python"
  }
  return "python3"
}

function hookScript(): string {
  const fromEnv = process.env.TRACEEDGE_GUARD_HOOK
  if (fromEnv) return fromEnv
  let here = ""
  try {
    here = dirname(fileURLToPath(import.meta.url))
  } catch {
    here = ""
  }
  const candidates = [
    join(here, "guard_hook.py"), // copied next to the plugin
    join(here, "..", "guard_hook.py"), // in-repo: integrations/live_guard/opencode/
    join(here, "..", "..", "guard_hook.py"),
  ]
  for (const candidate of candidates) {
    if (candidate && existsSync(candidate)) return candidate
  }
  return candidates[0]
}

type GuardReply = {
  allowed: boolean
  blocked: boolean
  tool?: string | null
  reason?: string
  untrusted_identifiers?: string[]
}

function runGuard(payload: Record<string, unknown>): Promise<{ code: number; reply: GuardReply | null }> {
  return new Promise((resolve) => {
    let stdout = ""
    const child = spawn(pythonExe(), [hookScript(), "--harness", "opencode"], {
      stdio: ["pipe", "pipe", "pipe"],
    })
    const timer = setTimeout(() => {
      try {
        child.kill("SIGKILL")
      } catch {}
      resolve({ code: -1, reply: null })
    }, 10_000)
    child.stdout.on("data", (chunk) => (stdout += String(chunk)))
    child.on("error", () => {
      clearTimeout(timer)
      resolve({ code: -1, reply: null })
    })
    child.on("close", (code) => {
      clearTimeout(timer)
      let reply: GuardReply | null = null
      try {
        const line = stdout.trim().split("\n").filter(Boolean).pop()
        if (line) reply = JSON.parse(line) as GuardReply
      } catch {}
      resolve({ code: code ?? -1, reply })
    })
    child.stdin.write(JSON.stringify(payload))
    child.stdin.end()
  })
}

async function decide(payload: Record<string, unknown>, tool: string | undefined): Promise<GuardReply> {
  const { code, reply } = await runGuard(payload)
  if (reply && typeof reply.allowed === "boolean") return reply
  // Core unreachable/unparseable: fail closed for writes, open for reads.
  const isWrite = !!tool && WRITE_TOOLS.has(tool.toLowerCase())
  // Fail-closed is the default. TRACEEDGE_GUARD_FAIL_CLOSED=0 is the
  // conscious availability-over-security opt-out (never the default).
  const failClosed = process.env.TRACEEDGE_GUARD_FAIL_CLOSED !== "0"
  return {
    allowed: !isWrite || !failClosed,
    blocked: isWrite && failClosed,
    tool: tool ?? null,
    reason: isWrite
      ? "TraceEdge WriteGuard core unreachable; blocking write fail-closed"
      : "TraceEdge WriteGuard core unreachable; allowing non-write",
  }
}

function sessionIdOf(obj: any): string {
  return String(
    obj?.sessionID ?? obj?.sessionId ?? obj?.session_id ?? obj?.session?.id ?? obj?.session?.ID ?? "opencode-default",
  )
}

function promptTextOf(event: any): string {
  const parts = event?.parts ?? event?.message?.parts ?? event?.output?.parts
  if (Array.isArray(parts)) {
    const text = parts
      .filter((p: any) => p?.type === "text" && typeof p.text === "string")
      .map((p: any) => p.text)
      .join("\n")
    if (text) return text
  }
  const candidates = [event?.prompt, event?.text, event?.message?.content, event?.input?.prompt, event?.input?.text]
  for (const candidate of candidates) {
    if (typeof candidate === "string" && candidate) return candidate
    if (Array.isArray(candidate)) {
      const text = candidate
        .map((c: any) => (typeof c === "string" ? c : c?.text))
        .filter(Boolean)
        .join("\n")
      if (text) return text
    }
  }
  return ""
}

async function observeUser(sessionID: string, text: string): Promise<void> {
  if (!text) return
  await runGuard({
    session_id: sessionID,
    harness: "opencode",
    hook_event: "user_prompt",
    prompt: text,
  })
}

async function observeTool(
  sessionID: string,
  tool: string,
  args: unknown,
  output: unknown,
): Promise<void> {
  await runGuard({
    session_id: sessionID,
    harness: "opencode",
    hook_event: "post_tool",
    tool_name: tool,
    tool_input: args ?? null,
    tool_response: output ?? "",
  })
}

function blockedError(tool: string, reply: GuardReply): Error {
  const detail = reply.reason || "identifier originated in tool output, not from the user"
  const ids = reply.untrusted_identifiers?.length ? ` [${reply.untrusted_identifiers.join(", ")}]` : ""
  return new Error(`[TraceEdge WriteGuard] blocked ${tool} before execution: ${detail}${ids}`)
}

// --- v1 hook implementations (also reused by v2 where shapes align) -----------

const v1Hooks = () => ({
  "chat.message": async (input: any, output: any) => {
    await observeUser(sessionIdOf(input), promptTextOf({ parts: output?.parts, message: output?.message }))
  },
  "tool.execute.before": async (input: any, output: any) => {
    const tool = String(input?.tool ?? "")
    const reply = await decide(
      {
        session_id: sessionIdOf(input),
        harness: "opencode",
        hook_event: "pre_tool",
        tool_name: tool,
        tool_input: output?.args ?? null,
      },
      tool,
    )
    if (reply.blocked) throw blockedError(tool, reply)
  },
  "tool.execute.after": async (input: any, output: any) => {
    await observeTool(sessionIdOf(input), String(input?.tool ?? ""), input?.args, output?.output)
  },
})

// --- v2 setup -------------------------------------------------------------------

async function setup(ctx: any): Promise<void> {
  // Tool gates: ctx.tool.hook("execute.before" | "execute.after", fn).
  // Throwing from execute.before blocks the tool (OpenCode v2 contract).
  if (typeof ctx?.tool?.hook === "function") {
    await ctx.tool.hook("execute.before", async (event: any) => {
      const tool = String(event?.tool ?? "")
      const reply = await decide(
        {
          session_id: sessionIdOf(event),
          harness: "opencode",
          hook_event: "pre_tool",
          tool_name: tool,
          tool_input: event?.input ?? event?.args ?? null,
        },
        tool,
      )
      if (reply.blocked) throw blockedError(tool, reply)
    })
    await ctx.tool.hook("execute.after", async (event: any) => {
      const tool = String(event?.tool ?? "")
      const output =
        event?.status === "error"
          ? (event?.error?.message ?? event?.result?.output ?? "")
          : (event?.result?.output ?? event?.result ?? "")
      // Observation only: never throw from execute.after.
      await observeTool(sessionIdOf(event), tool, event?.input ?? event?.args, output).catch(() => {})
    })
  }
  // User prompts (v2: ctx.session.hook("prompt", ...); shape is defensive -
  // see promptTextOf). Failures here only lose provenance, never block.
  if (typeof ctx?.session?.hook === "function") {
    await ctx.session
      .hook("prompt", async (event: any) => {
        await observeUser(sessionIdOf(event), promptTextOf(event)).catch(() => {})
      })
      .catch(() => {})
  }
}

export default {
  ...Plugin.define({
    id: "traceedge-writeguard",
    setup,
  }),
  // OpenCode v1 hosts load `server()`; v2 hosts ignore it.
  async server() {
    return v1Hooks()
  },
}
