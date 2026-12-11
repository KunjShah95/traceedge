---
name: agent-completion-ping
description: Notify the user when a coding agent finishes a task, and set up that notification. Use this skill whenever the user asks to be pinged, alerted, notified, or told when an agent completes, finishes, stops, or goes idle - especially for OpenCode (session.idle), Claude Code (Stop/SubagentStop hooks), or any hook/plugin-based agent - or asks for desktop notifications, terminal bells, or a completion log for agent runs.
compatibility: Python 3.9+ on Windows, macOS or Linux. Optional hooks for Claude Code and plugins for OpenCode.
---

# Agent Completion Ping

Send the user a notification the moment an agent finishes its turn, so they can walk away and come back when the work is done.

Two layers:

1. **`scripts/ping.py`** - the notifier. Cross-platform, dependency-free, never blocks the agent.
2. **Platform wiring** - hooks/plugins that call it automatically when the agent completes.

## Quick use

```bash
python scripts/ping.py --agent opencode --event completed
python scripts/ping.py --agent claude-code --event Stop --dry-run
```

Claude Code hook JSON arrives on stdin; `ping.py` reads `cwd` and `session_id` from it and includes the project name in the message.

Options:

| Flag | Meaning |
|---|---|
| `--agent`, `--event` | Labels used in the title and the log |
| `--title`, `--message` | Override the generated text |
| `--dry-run` | Print the notification JSON, send nothing |
| `--no-desktop` | Log only |
| `--log`, `--state` | Override `~/.traceedge/pings.log` / `ping-state.json` |
| `--dedupe-seconds` | Suppress repeats of the same agent/event/session within N seconds |
| `--strict` | Re-raise errors (default: swallow so hooks never fail the agent) |

Windows uses a PowerShell toast, macOS `osascript`, Linux `notify-send`. If no channel works it writes a bell + message to stderr. Every ping is appended to the JSONL log, which contains metadata only (no prompts or file contents).

## Wiring it up

Run the installer in dry-run mode first, then apply:

```bash
python scripts/install.py
python scripts/install.py --apply
```

It prints every file it would touch. With `--apply` it:

1. Copies this skill to `~/.config/opencode/skills/agent-completion-ping/`.
2. Writes an OpenCode plugin to `~/.config/opencode/plugins/agent-completion-ping.ts` that pings on `session.idle`.
3. Merges `Stop` and `SubagentStop` hooks into `~/.claude/settings.json` (backup kept, existing hooks preserved).

Use `--opencode-home`, `--claude-home` or `--python` to override detected paths.

## Platform facts

- OpenCode V2 plugin API: `Plugin.define({ id, setup(ctx) })` from `@opencode/plugin`; subscribe with `ctx.event.subscribe({ types: ["session.idle"], signal })` and return a cleanup function.
- Claude Code hooks: `Stop` fires when the agent finishes responding, `SubagentStop` when a subagent finishes. Handlers live under `hooks.<Event>[].hooks[]` with `type: "command"`.
- On Windows, hook commands in exec form need a real executable, so the installer writes the absolute Python path with `args`.

## Troubleshooting

- Nothing appears on Windows: notifications may be off in Focus Assist; the script falls back to a beep and still logs the ping.
- Hook does not run: check `~/.claude/settings.json` is valid JSON and the Python path exists.
- Plugin does not load: confirm the file is under `~/.config/opencode/plugins/`, then run `/reload` in OpenCode.
- Verify the notifier alone: `python scripts/ping.py --dry-run`.
