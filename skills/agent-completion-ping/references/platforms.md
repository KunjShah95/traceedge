# Platform event reference

Checked 2026-12-08 against the official docs.

## OpenCode (V2)

Plugin package format:

```ts
import { Plugin } from "@opencode/plugin"

export default Plugin.define({
  id: "agent-completion-ping",
  setup(ctx) {
    const controller = new AbortController()
    void (async () => {
      for await (const event of ctx.event.subscribe({
        types: ["session.idle"],
        signal: controller.signal,
      })) {
        // ping here
      }
    })()
    return () => controller.abort()
  },
})
```

Relevant event types from the V2 event schema:

| Event | Meaning |
|---|---|
| `session.idle` | Agent finished the turn and is idle - the completion signal |
| `session.execution.succeeded` | Execution finished successfully |
| `session.execution.failed` | Execution failed |
| `session.execution.interrupted` | Execution interrupted |

Local plugins load from `.opencode/plugins/` or are listed under `plugins` in
`opencode.json(c)`. Global plugins live in `~/.config/opencode/plugins/`.

## Claude Code

Hook locations: `~/.claude/settings.json` (all projects),
`.claude/settings.json` (project), `.claude/settings.local.json` (local).

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python",
            "args": ["C:/path/to/ping.py", "--agent", "claude-code", "--event", "Stop"]
          }
        ]
      }
    ]
  }
}
```

| Event | Fires when |
|---|---|
| `Stop` | Claude finishes responding (turn end) |
| `SubagentStop` | A subagent finishes |
| `Notification` | Claude Code sends a notification (`agent_completed`, `permission_prompt`, `idle_prompt`, ...) |
| `SessionEnd` | Session terminates |

Hook input arrives as JSON on stdin, including `cwd`, `session_id` and
`hook_event_name`; `ping.py` reads it and includes the project name in the
message.

On Windows, exec-form handlers (`args` present) need a real executable, so use
the absolute `python.exe` path. Without `args`, the command runs through a
shell (Git Bash, or PowerShell if Git Bash is missing).
