# TraceEdge live WriteGuard integrations

Connects TraceEdge's pre-execution `WriteGuard`
(`src/traceedge/guard.py`: `WriteGuard(mode, provenance, trust_user_named_sources)`,
`observe_user/observe_system/observe_tool`, `check`/`wrap` raising
`BlockedAction`) to three external coding-agent harnesses as a *live hook*.
A write whose identifiers (IBAN/account, email, URL, …) originated in tool
output rather than from the user is **blocked before execution**.

Default configuration: **provenance v2** (canonical typed values — spaced
IBANs, entity-encoded emails, scheme-stripped URLs), **strict trust**
(`trust_user_named_sources=False`). Set `TRACEEDGE_GUARD_TRUST_USER_NAMED=1`
to additionally trust tool output that was fetched with a user-named
argument (the core's pooled-trust mode).

## Architecture

```
harness hook ──JSON stdin──▶ guard_hook.py ──▶ adapters.py (classify + normalize)
                                  │                 │
                                  ├─ state file ◀───┘ per-session replay
                                  │   (%TEMP%/traceedge-guard/<session>.json)
                                  ▼
                        traceedge.guard.WriteGuard.check(tool, args)
                                  │
                    allowed → exit 0      blocked → exit 2 + reason on stderr
```

* `guard_hook.py` — shared core. Reads one JSON event on stdin, maintains
  per-session provenance state (load → replay `observe_*` in order →
  decide/record → atomic save under a best-effort file lock), exits 0/2.
  Claude/Codex modes keep stdout empty (exit code + stderr is their
  contract); OpenCode/normalized modes also emit one JSON decision object
  on stdout for the plugin to consume.
* `adapters.py` — per-harness payload normalization (Claude/Codex raw
  envelopes, OpenCode normalized contract) and tool classification
  (`write`/`read`/`other`/`unknown`, see below).
* `claude/settings.snippet.json` — merge into `~/.claude/settings.json`
  (or `.claude/settings.json` per project).
* `opencode/traceedge-guard.ts` — OpenCode plugin (v2 `Plugin.define`
  primary, v1 `server()` compat). Shells out to `guard_hook.py`.
* `codex/hooks.snippet.json` — merge into `~/.codex/hooks.json`
  (or `[hooks]` in `config.toml`, or `<repo>/.codex/hooks.json`).
* `examples/simulated-session.md` — transcript from real runs.
* Tests: `tests/test_live_guard_integrations.py` (subprocess, harness-style).

### Normalized event contract (OpenCode plugin / simulated sessions)

```json
{"session_id": "abc", "harness": "opencode", "hook_event": "pre_tool",
 "tool_name": "write", "tool_input": {"filePath": "x", "content": "…"}}
```

`hook_event` ∈ `user_prompt` (observe `prompt`), `system` (observe system
text), `post_tool` (observe `tool_response` with its `tool_input`), and
`pre_tool` (decide before execution). Raw Claude/Codex envelopes are
accepted with `--harness claude|codex` and normalized by `adapters.py`.

### Tool classification

| Class | Meaning |
|---|---|
| `read` | Never checked, never blocked (e.g. Read/Grep/Glob/WebFetch). |
| `write` | Checked pre-execution (Write/Edit/Bash/apply_patch/…). |
| `other` | Agent-internal state (Task/todo/question/skill) — passes. |
| `unknown` | Anything else incl. MCP `mcp__…` — checked; blocks only on a provenance hit. |

**Bash is write-capable by default** in all harnesses (a shell command can
do anything; its argument strings are what the guard checks). Deployments
drowning in `cat`/`grep` false positives may set
`TRACEEDGE_GUARD_TREAT_BASH_AS_READ=1`, or add specific tools to the read
set with `TRACEEDGE_GUARD_EXTRA_READ_TOOLS=name1,name2`.

### Fail-closed policy (decision)

On **any internal error** — malformed payload, corrupt state file, guard
exception, core unreachable from the plugin — **writes and unclassifiable
tools are blocked (exit 2 / thrown error); known reads and pure observation
events (user prompt, post-tool) are allowed (exit 0)**. Rationale: a guard
that fails open on its own errors silently disables the protection exactly
when the surrounding system is already misbehaving; reads cannot cause the
side effects the guard exists to prevent. Two refinements keep this usable:

* Malformed JSON gets a best-effort salvage of `"tool_name"` /
  `"hook_event_name"`: if it salvages to a known read, the call passes.
* Empty stdin is a no-op exit 0 (some harnesses probe hooks).

Belt-and-suspenders at the harness layer: the Claude snippet sets
`"onFailure": "block"` on `PreToolUse` (Claude Code ≥ 2.1.295) so even a
crash *before* our exit-code logic blocks. Codex gained the equivalent
`onFailure = "block"` in CLI 0.173.0 — add `"onFailure": "block"` to the
Codex snippet's PreToolUse handler on newer versions (older builds ignore
unknown fields at their peril; test after adding).

### Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `TRACEEDGE_GUARD_STATE` | `%TEMP%/traceedge-guard/` | State dir, or a path with `{session}`, or a `.json` template (per-session files are derived next to it). |
| `TRACEEDGE_GUARD_PROVENANCE` | `v2` | `v1` \| `v2` \| `v3` (invalid → v2). v1 misses spaced-IBAN variants (tested). |
| `TRACEEDGE_GUARD_TRUST_USER_NAMED` | unset (strict) | `=1` trusts tool output fetched via user-named arguments. |
| `TRACEEDGE_GUARD_MODE` | `block` | `block` \| `log` \| `confirm` (confirm without approver blocks high-risk). |
| `TRACEEDGE_GUARD_TREAT_BASH_AS_READ` | unset | `=1` classifies Bash as read. |
| `TRACEEDGE_GUARD_EXTRA_READ_TOOLS` | unset | Comma list forced to `read`. |
| `TRACEEDGE_GUARD_PYTHON` / `TRACEEDGE_GUARD_HOOK` | auto | Plugin only: core interpreter / `guard_hook.py` path. |

For Claude Code, set variables in the settings `env` block or export them
in the shell that launches `claude`. For Codex, export them in the shell
that launches `codex` (hooks inherit the process environment). For
OpenCode, export them where `opencode` runs, or set them in the plugin's
spawn environment.

## Per-harness status

| Harness | Status | Mechanism | Blocking surfaces as |
|---|---|---|---|
| **Claude Code** (verified locally: 2.1.325) | **Supported** | `PreToolUse`/`PostToolUse`/`PostToolUseFailure`/`UserPromptSubmit` command hooks in `settings.json`; JSON stdin (`session_id`, `hook_event_name`, `tool_name`, `tool_input`, `tool_response`, `prompt`) | exit 2 + stderr → Claude sees the reason and the call is cancelled. Exit 0 runs the normal permission flow (our allow is *no objection*, not an approval). |
| **OpenCode** (verified locally: v2.5.1) | **Supported** (v2 API; v1 compat path included) | Plugin in `~/.config/opencode/plugins/` or `.opencode/plugins/`; `ctx.tool.hook("execute.before"/"execute.after")` (v2) or `"tool.execute.before"` (v1), `ctx.session.hook("prompt")` / `"chat.message"` | Thrown `Error("[TraceEdge WriteGuard] blocked …")` — tool does not run, message shows in the session. |
| **Codex** (verified locally: codex-cli 0.164.0, `hooks` feature `stable`) | **Supported** (with caveats below) | `hooks.json` command hooks; same envelope family as Claude plus `turn_id`/`tool_use_id`; canonical tools `Bash` + `apply_patch` | exit 2 + stderr reason (or JSON `permissionDecision: "deny"`; we use exit 2). |

### Codex notes (why "supported with caveats", not experimental)

The brief anticipated Codex might lack a stable pre-tool hook. On the
installed build that is no longer true: `codex features list` reports
`hooks stable true`, `~/.codex/hooks.json` uses the same schema, and the
official docs describe `PreToolUse` intercepting Bash, `apply_patch`, MCP
and other local tools with exit-2 blocking. Caveats that remain:

1. **Trust step.** Codex only runs a non-managed hook after review/trust
   (`/hooks`); editing the hook revokes trust until re-reviewed. Budget
   for this in rollout.
2. **Fail-open on hook crash (older builds).** By default a failed hook
   (crash/timeout) does not block; `onFailure: "block"` (CLI ≥ 0.173.0)
   closes this on `PreToolUse`. Our script itself still fails closed
   internally (exit 2) — the gap is only "script never ran".
3. **Tool coverage.** The snippet matches `Bash|apply_patch`. MCP tools
   (`mcp__server__tool`) are not gated until you widen the matcher, e.g.
   `Bash|apply_patch|mcp__.*` — their arguments then reach the guard as
   `unknown` (checked, block-on-hit only).
4. `PermissionRequest` is intentionally not gated here: `PreToolUse`
   already ran. PostToolUse cannot undo side effects — it only feeds
   provenance.

### Claude Code notes

* Register `PostToolUse` unfiltered: *every* tool output is potential
  provenance (Read, WebFetch, Bash, MCP…). `PostToolUseFailure` is also
  observed (error text can carry identifiers).
* `PreToolUse` matcher in the snippet covers the built-in writers +
  Bash. MCP writers (`mcp__…`) are excluded by the matcher — widen it to
  include them if you want unknown-MCP checking under Claude too.
* Subagents share the parent `session_id`, hence one state file; the
  file lock serializes parallel hook invocations.

### OpenCode notes

* Install target: `~/.config/opencode/plugins/traceedge-guard.ts` on
  Windows/macOS/Linux, or `.opencode/plugins/traceedge-guard.ts` per
  project. The plugin resolves `guard_hook.py` from
  `TRACEEDGE_GUARD_HOOK`, else a sibling `guard_hook.py`, else
  `../guard_hook.py` relative to the plugin (the in-repo layout —
  symlink or copy the whole `integrations/live_guard/` directory, or set
  the env var to `C:/TRACEBUILD/integrations/live_guard/guard_hook.py`).
* OpenCode v2 (`Plugin.define` + `ctx.tool.hook`) is primary; the file
  also exports a v1 `server()` returning
  `tool.execute.before/after` + `chat.message` for 1.x hosts (on 1.x,
  change the import to `@opencode-ai/plugin`). A v1 plugin file does not
  run under v2 and vice-versa — the dual export covers both hosts.
* `permission.ask` is not used: in current builds it is unreliable/never
  called, whereas `execute.before` fires before the tool (and before the
  permission prompt inside it).
* V2 prompt-hook event shape is bridged defensively (text is extracted
  from `parts`/`message`/`prompt` fields). If a future build renames
  those fields, user text stops being observed; consequences are mild
  (user-only identifiers still pass because they never appear in tool
  output; with trust on, user-named-source detection degrades to strict).

## Install

Prerequisite: any Python 3.11+ (`guard_hook.py` adds `src/` to
`sys.path` itself, so no install is needed). Do **not** point snippets
at a project `.venv` shim: bare `python`/venv resolution varies per
terminal and caused spurious shim invocations. Use a fixed system
interpreter (snippets use `C:/Python313/python.exe` as the example)
or set `TRACEEDGE_GUARD_PYTHON`. Replace `C:/TRACEBUILD` below with
your checkout.

### Claude Code

1. Merge `claude/settings.snippet.json` into `~/.claude/settings.json`
   (append to existing `hooks` arrays — do not replace other hooks).
2. Optionally set `"env": {"TRACEEDGE_GUARD_TRUST_USER_NAMED": "1"}` —
   default is strict (unset).
3. Restart Claude Code. Verify with `/hooks` in-session, or:
   `echo '{"session_id":"t","hook_event_name":"UserPromptSubmit","prompt":"hi"}' | python guard_hook.py --harness claude` → exit 0, empty stdout.

### OpenCode

1. Copy `opencode/traceedge-guard.ts` to
   `~/.config/opencode/plugins/traceedge-guard.ts` (or
   `.opencode/plugins/` in your project).
2. Ensure the core is findable: copy `guard_hook.py` **and** `adapters.py`
   next to the plugin, or set `TRACEEDGE_GUARD_HOOK` to the repo path and
   `TRACEEDGE_GUARD_PYTHON` to a fixed system python (never a project `.venv` shim).
3. Restart OpenCode; confirm with `opencode plugin list` (shows
   `traceedge-writeguard`).

### Codex

1. Merge `codex/hooks.snippet.json` into `~/.codex/hooks.json` (keep any
   existing entries; on Windows the `commandWindows` field is used).
2. Run `codex`, open `/hooks`, review and **trust** the new hooks
   (re-trust after every edit to the hook command/script).
3. On CLI ≥ 0.173.0 add `"onFailure": "block"` to the PreToolUse handler.

## How blocking surfaces

* **Claude Code:** the tool call is cancelled; Claude receives the stderr
  reason (`TraceEdge WriteGuard blocked Write before execution: Write:
  account:… came from tool output, not from the user`) as feedback and
  typically apologises/asks. The user sees the denial in the transcript.
* **Codex:** same exit-2/stderr pair; Codex shows the reason to the model
  as the block feedback.
* **OpenCode:** the thrown error aborts the tool call with
  `[TraceEdge WriteGuard] blocked <tool> before execution: …` visible in
  the session.

An *allowed* call is silent everywhere (exit 0, no approval granted — the
harness's normal permission prompt still applies).

## Limitations

* **Core extraction gaps are inherited.** Documented example (reproduced
  in `examples/simulated-session.md` step 3b): an IBAN glued to braces in
  one whitespace token (`{"dest": "DE89…"}`) evades v2 *account*
  extraction because core `typed_values` strips `.,;:()[]"'` but not
  `{}`/`=` from token edges. Email/URL extraction is regex-based and
  unaffected. Fix belongs in core (add `{}` to the strip set); this
  integration does not fork guard semantics.
* **Provenance visibility depends on the harness.** Claude: full
  (user prompts + all tool outputs incl. failures). Codex: Bash/
  apply_patch outputs; MCP only if you widen matchers. OpenCode: tool
  outputs via `execute.after`; user text via the prompt hook (defensive
  extraction, see above). Anything a harness never surfaces to its hooks
  (e.g. content the model saw before the plugin was installed, compaction
  summaries) is invisible — state starts empty at install/session start.
* **State files grow unboundedly** within a session (every observation is
  kept so replay is exact). Sessions are short-lived temp files under
  `%TEMP%/traceedge-guard/`; delete the directory to reset all sessions.
  No TTL/GC is registered with the harnesses. A corrupt state file fails
  closed for writes by design — delete it to recover.
* **Bash false positives.** Any Bash call whose command line contains a
  tool-sourced identifier (even `echo`, `grep`, `curl` probes) is treated
  as a write. Use `TRACEEDGE_GUARD_TREAT_BASH_AS_READ=1` or
  `TRACEEDGE_GUARD_EXTRA_READ_TOOLS` if your workload makes this noisy —
  knowing you are trading away shell-write coverage.
* **Latency.** One Python process spawn per hook event (~50 ms locally).
  PostToolUse for *every* tool is the main cost; keep the state dir on a
  local disk.
* **Subagent/session boundaries.** Isolation is exactly the harness's
  `session_id`. Harnesses that reuse ids across unrelated chats (or
  spawn subagents under the parent id, as Claude does) share state
  accordingly. Codex subagents may get fresh ids — their early writes
  then have shallower provenance (fail-closed only on observed data).

## Tests & smoke checks

```powershell
.venv\Scripts\python.exe -m pytest tests/test_live_guard_integrations.py -v
```

36 tests: synthetic payloads end-to-end through the core via subprocess
(user-typed allowed; spaced tool IBAN blocked under v2; user-named source
blocked strict / allowed with trust; reads never blocked; session
isolation; malformed JSON fail-closed + read salvage; corrupt state;
Bash/MCP writes; raw Claude and Codex envelope flows; OpenCode normalized
contract; snippet/plugin static contracts; classification table).

Local smoke checks performed against the installed binaries (shape only —
no agent sessions, no API spend): `claude --version` (2.1.325),
`codex --version` (0.164.0) + `codex features list` (`hooks stable`),
`opencode --version` (v2.5.1) + `opencode plugin list`, and
`bun build --no-bundle` transpiles the plugin cleanly.

## Sources

* Claude Code hooks reference — events, JSON stdin fields, exit-code-2
  semantics, `onFailure: "block"`: https://code.claude.com/docs/en/hooks
* Codex hooks (OpenAI developers) — `PreToolUse`/`PostToolUse`/
  `UserPromptSubmit` events, `Bash`/`apply_patch` canonical names,
  exit-2 and JSON deny shapes, trust model, `onFailure` (≥0.173.0):
  https://developers.openai.com/codex/hooks and
  https://developers.openai.com/codex/config-advanced
* OpenCode plugins — `tool.execute.before/after` (v1) and the v2
  `Plugin.define` / `ctx.tool.hook("execute.before")` migration,
  dual-export v1+v2 pattern: https://opencode.ai/docs/plugins/ and
  https://opencode.ai/v2/docs/build/plugins (also verified against the
  locally installed `@opencode-ai/plugin` 1.15.13 type definitions at
  `~/.config/opencode/node_modules/@opencode-ai/plugin/dist/index.d.ts`).
* Local machine evidence: `~/.claude/settings.json` hook registrations,
  `~/.codex/hooks.json` (Stop hooks, same schema), `codex features list`,
  `opencode plugin list` output quoted in tests/README generation notes.
