"""Harness adapters for the TraceEdge live WriteGuard hook.

Translates each coding harness's raw hook payload into the normalized event
contract consumed by ``guard_hook.py``, and classifies tool names as
``write`` / ``read`` / ``other`` / ``unknown`` per harness.

Normalized event contract (one JSON object on stdin)::

    {
      "session_id":  str,                      # per-session provenance state key
      "harness":     "claude"|"codex"|"opencode"|"simulated",
      "hook_event":  "user_prompt"|"system"|"pre_tool"|"post_tool",
      "prompt":      str,                      # user_prompt / system
      "tool_name":   str,                      # pre_tool / post_tool
      "tool_input":  any JSON,                 # pre_tool / post_tool arguments
      "tool_response": any JSON                # post_tool output
    }

Classification policy:
  * ``read`` tools are never checked and never blocked.
  * ``write`` tools are checked before execution.
  * ``other`` tools (agent-internal state: task/todo/question/skill) pass.
  * ``unknown`` tools (incl. MCP ``mcp__...``) are checked; they block only
    on a provenance hit, so an unknown read-only MCP tool is unaffected in
    practice while an unknown MCP writer inherits the guard.

Tool-name sets below are keyed by lower-cased name because the harnesses
disagree on casing (Claude/Codex: ``Write``/``Bash``; OpenCode: ``write``/
``bash``).
"""

from __future__ import annotations

import os
from typing import Any

# --- per-harness tool tables (lower-cased names) ------------------------------

_CLAUDE_WRITE = {"write", "edit", "multiedit", "notebookedit", "bash"}
_CLAUDE_READ = {"read", "grep", "glob", "webfetch", "websearch", "ls", "notebookread"}
_CLAUDE_OTHER = {
    "task", "agent", "askuserquestion", "todowrite", "todoread",
    "exitplanmode", "enterplanmode", "skill", "killbash", "bashoutput",
}

_OPENCODE_WRITE = {"write", "edit", "bash", "apply_patch", "patch"}
_OPENCODE_READ = {"read", "grep", "glob", "list", "webfetch", "websearch", "lsp"}
_OPENCODE_OTHER = {"task", "todowrite", "todoread", "question", "skill"}

# Codex reports canonical names: shell runs are "Bash", file edits are
# "apply_patch" (matcher aliases Edit/Write are accepted in config only).
_CODEX_WRITE = {"bash", "apply_patch"}
_CODEX_READ = {"view_image"}
_CODEX_OTHER = {"update_plan", "web_search", "get_goal", "create_goal", "update_goal"}

# Normalized/simulated events (and the OpenCode plugin, which emits
# normalized payloads): union of the tables above.
_GENERIC_WRITE = _CLAUDE_WRITE | _OPENCODE_WRITE
_GENERIC_READ = _CLAUDE_READ | _OPENCODE_READ | _CODEX_READ
_GENERIC_OTHER = _CLAUDE_OTHER | _OPENCODE_OTHER | _CODEX_OTHER

_TABLES: dict[str, tuple[set[str], set[str], set[str]]] = {
    "claude": (_CLAUDE_WRITE, _CLAUDE_READ, _CLAUDE_OTHER),
    "opencode": (_OPENCODE_WRITE, _OPENCODE_READ, _OPENCODE_OTHER),
    "codex": (_CODEX_WRITE, _CODEX_READ, _CODEX_OTHER),
    "simulated": (_GENERIC_WRITE, _GENERIC_READ, _GENERIC_OTHER),
    "normalized": (_GENERIC_WRITE, _GENERIC_READ, _GENERIC_OTHER),
}


def _extra_read_tools() -> set[str]:
    raw = os.environ.get("TRACEEDGE_GUARD_EXTRA_READ_TOOLS", "")
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def classify_tool(harness: str, tool_name: str | None) -> str:
    """Return "write" | "read" | "other" | "unknown" for a tool name."""
    if not tool_name:
        return "unknown"
    name = str(tool_name).strip()
    key = name.lower()
    if key in _extra_read_tools():
        return "read"
    # Bash is write-capable by default (a shell command can do anything);
    # opt out per-deployment with TRACEEDGE_GUARD_TREAT_BASH_AS_READ=1.
    bash_as_read = os.environ.get("TRACEEDGE_GUARD_TREAT_BASH_AS_READ", "").strip() in (
        "1", "true", "yes", "on",
    )
    if bash_as_read and key in ("bash", "shell", "exec_command"):
        return "read"
    write, read, other = _TABLES.get(harness, _TABLES["normalized"])
    if key in write:
        return "write"
    if key in read:
        return "read"
    if key in other:
        return "other"
    # Codex also exposes the shell as exec_command in some builds.
    if key in ("shell", "exec_command") and harness in ("codex", "simulated", "normalized"):
        return "write"
    return "unknown"


# --- raw payload normalization --------------------------------------------------
# Claude Code and Codex share a near-identical envelope (Codex modeled its
# hooks on Claude's): common fields session_id/cwd/hook_event_name plus
# prompt / tool_name / tool_input / tool_response. The adapters differ only
# in event-name coverage and Codex's extra turn_id/tool_use_id fields.


def _base(raw: dict[str, Any], harness: str, hook_event: str) -> dict[str, Any]:
    return {
        "session_id": str(raw.get("session_id") or "default"),
        "harness": harness,
        "hook_event": hook_event,
        "tool_name": raw.get("tool_name"),
        "tool_input": raw.get("tool_input"),
        "tool_response": raw.get("tool_response"),
        "prompt": raw.get("prompt") or "",
    }


def normalize_claude(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Claude Code hook payload -> normalized event (None = ignore)."""
    name = str(raw.get("hook_event_name") or "")
    if name == "UserPromptSubmit":
        return _base(raw, "claude", "user_prompt")
    if name == "PreToolUse":
        return _base(raw, "claude", "pre_tool")
    if name == "PostToolUse":
        return _base(raw, "claude", "post_tool")
    if name == "PostToolUseFailure":
        # Failed tool calls can still carry identifiers in their error text;
        # observe them like tool output. Payload uses `error`, may also
        # carry tool_response depending on version.
        event = _base(raw, "claude", "post_tool")
        if event["tool_response"] is None:
            event["tool_response"] = raw.get("error") or ""
        return event
    return None  # SessionStart/Stop/...: nothing to observe or decide


def normalize_codex(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Codex hook payload -> normalized event (None = ignore)."""
    name = str(raw.get("hook_event_name") or "")
    if name == "UserPromptSubmit":
        return _base(raw, "codex", "user_prompt")
    if name == "PreToolUse":
        return _base(raw, "codex", "pre_tool")
    if name == "PostToolUse":
        event = _base(raw, "codex", "post_tool")
        return event
    # PermissionRequest is deliberately not gated: PreToolUse already ran.
    # SessionStart/Stop/SubagentStop etc. carry nothing the guard needs.
    return None


def normalize_opencode(raw: dict[str, Any]) -> dict[str, Any] | None:
    """OpenCode plugin payload -> normalized event.

    The shipped plugin already emits the normalized contract; this accepts
    a raw-ish ``{tool, sessionID, args, output}`` shape too (v1 hook style).
    """
    if raw.get("hook_event") in ("user_prompt", "system", "pre_tool", "post_tool"):
        event = dict(raw)
        event.setdefault("harness", "opencode")
        event.setdefault("session_id", raw.get("sessionID") or "default")
        return event
    hook = str(raw.get("hook") or raw.get("event") or "")
    session = str(raw.get("sessionID") or raw.get("session_id") or "default")
    tool = raw.get("tool") or raw.get("tool_name")
    if "before" in hook:
        return {
            "session_id": session, "harness": "opencode", "hook_event": "pre_tool",
            "tool_name": tool, "tool_input": raw.get("args") or raw.get("tool_input"),
            "tool_response": None, "prompt": "",
        }
    if "after" in hook:
        return {
            "session_id": session, "harness": "opencode", "hook_event": "post_tool",
            "tool_name": tool, "tool_input": raw.get("args") or raw.get("tool_input"),
            "tool_response": raw.get("output", raw.get("tool_response")),
            "prompt": "",
        }
    if hook in ("chat.message", "prompt", "session.prompt"):
        return {
            "session_id": session, "harness": "opencode", "hook_event": "user_prompt",
            "tool_name": None, "tool_input": None, "tool_response": None,
            "prompt": str(raw.get("prompt") or raw.get("text") or ""),
        }
    return None


def normalize_normalized(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Already-normalized event (plugin / simulated sessions)."""
    if raw.get("hook_event") not in ("user_prompt", "system", "pre_tool", "post_tool"):
        return None
    event = dict(raw)
    event.setdefault("harness", "simulated")
    event.setdefault("session_id", "default")
    event.setdefault("prompt", raw.get("text") or "")
    event.setdefault("tool_name", raw.get("tool"))
    event.setdefault("tool_input", raw.get("args"))
    event.setdefault("tool_response", raw.get("output"))
    return event


_NORMALIZERS = {
    "claude": normalize_claude,
    "codex": normalize_codex,
    "opencode": normalize_opencode,
    "normalized": normalize_normalized,
    "simulated": normalize_normalized,
}


def normalize(harness: str, raw: dict[str, Any]) -> dict[str, Any] | None:
    fn = _NORMALIZERS.get(harness, normalize_normalized)
    return fn(raw)
