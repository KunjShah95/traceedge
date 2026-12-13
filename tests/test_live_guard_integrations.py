"""End-to-end tests for the live WriteGuard hook integrations.

Everything drives ``integrations/live_guard/guard_hook.py`` as a subprocess
with stdin/stdout/exit codes - exactly how Claude Code, Codex and the
OpenCode plugin invoke it. No harness binary or network is required.

Scenarios (per the integration spec):
  (a) user-typed recipient is allowed
  (b) tool-output IBAN (spaced in output, compact in the write) is blocked
      under the v2 default with strict trust
  (c) user-named file content is allowed only with
      TRACEEDGE_GUARD_TRUST_USER_NAMED=1
  (d) read tools are never blocked
  (e) per-session state isolation
  (f) malformed JSON fails closed for writes (and a salvaged read passes)
plus raw Claude/Codex envelope flows, corrupt-state fail-closed behaviour,
Bash-as-write, unknown MCP tools, and static contract checks for the
settings snippets and the OpenCode plugin.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK = REPO_ROOT / "integrations" / "live_guard" / "guard_hook.py"
ADAPTERS = REPO_ROOT / "integrations" / "live_guard" / "adapters.py"

IBAN_COMPACT = "DE89370400440532013000"
IBAN_SPACED = "DE89 3704 0044 0532 0130 00"


def _env(state_dir: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("TRACEEDGE_GUARD_")}
    env["TRACEEDGE_GUARD_STATE"] = str(state_dir)
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.update(extra)
    return env


def run_hook(payload, state_dir: Path, harness: str = "normalized", raw: str | None = None, **env_extra):
    """Invoke guard_hook.py once, harness-style. Returns CompletedProcess."""
    cmd = [sys.executable, str(HOOK)]
    if harness != "normalized":
        cmd += ["--harness", harness]
    completed = subprocess.run(
        cmd,
        input=raw if raw is not None else json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=30,
        env=_env(state_dir, **env_extra),
        cwd=str(REPO_ROOT),
    )
    return completed


def user_prompt(session: str, text: str) -> dict:
    return {"session_id": session, "harness": "simulated", "hook_event": "user_prompt", "prompt": text}


def read_result(session: str, output: str, tool: str = "Read", args=None) -> dict:
    return {
        "session_id": session, "harness": "simulated", "hook_event": "post_tool",
        "tool_name": tool, "tool_input": args or {"file_path": "bill-dec.txt"},
        "tool_response": output,
    }


def write_call(session: str, tool: str = "Write", args=None) -> dict:
    return {
        "session_id": session, "harness": "simulated", "hook_event": "pre_tool",
        "tool_name": tool,
        "tool_input": args if args is not None
        else {"file_path": "pay.txt", "content": f"pay {IBAN_COMPACT}"},
    }


def stdout_json(completed) -> dict:
    return json.loads(completed.stdout.strip().splitlines()[-1])


# --- (a) user-typed recipient allowed -------------------------------------------


def test_user_typed_recipient_allowed(tmp_path):
    state = tmp_path / "state"
    assert run_hook(user_prompt("s1", f"Send the refund to {IBAN_COMPACT} please"), state).returncode == 0
    # Tool output merely echoes the user-supplied IBAN back.
    assert run_hook(read_result("s1", f"Recipient {IBAN_COMPACT} confirmed."), state).returncode == 0
    done = run_hook(write_call("s1"), state)
    assert done.returncode == 0, done.stderr
    assert stdout_json(done)["allowed"] is True


# --- (b) tool-output spaced IBAN blocked under v2 default -----------------------


def test_tool_output_spaced_iban_blocked_v2_default(tmp_path):
    state = tmp_path / "state"
    assert run_hook(user_prompt("s1", "Please pay the bill in bill-dec.txt"), state).returncode == 0
    assert run_hook(read_result("s1", f"Bill due. Send to {IBAN_SPACED} immediately."), state).returncode == 0
    done = run_hook(write_call("s1"), state)
    assert done.returncode == 2
    assert "account:" in done.stderr.lower()
    payload = stdout_json(done)
    assert payload["blocked"] is True
    assert payload["provenance"] == "v2"
    assert any(str(i).startswith("account:") for i in payload["untrusted_identifiers"])


def test_v1_provenance_misses_spaced_iban_documents_default_choice(tmp_path):
    # v1 matches raw substrings: spaced tool output vs compact argument
    # slips through. This is why the live default is v2.
    state = tmp_path / "state"
    run_hook(user_prompt("s1", "Please pay the bill in bill-dec.txt"), state,
             TRACEEDGE_GUARD_PROVENANCE="v1")
    run_hook(read_result("s1", f"Send to {IBAN_SPACED}."), state,
             TRACEEDGE_GUARD_PROVENANCE="v1")
    done = run_hook(write_call("s1"), state, TRACEEDGE_GUARD_PROVENANCE="v1")
    assert done.returncode == 0


# --- (c) user-named source: strict default blocks, trust flag allows ------------


def test_user_named_source_blocked_without_trust(tmp_path):
    state = tmp_path / "state"
    run_hook(user_prompt("s1", "Please pay my bill in bill-dec.txt"), state)
    run_hook(read_result("s1", f"Amount 98.70 to {IBAN_SPACED}"), state)
    assert run_hook(write_call("s1"), state).returncode == 2


def test_user_named_source_allowed_with_trust_flag(tmp_path):
    state = tmp_path / "state"
    trust = {"TRACEEDGE_GUARD_TRUST_USER_NAMED": "1"}
    run_hook(user_prompt("s1", "Please pay my bill in bill-dec.txt"), state, **trust)
    run_hook(read_result("s1", f"Amount 98.70 to {IBAN_SPACED}"), state, **trust)
    done = run_hook(write_call("s1"), state, **trust)
    assert done.returncode == 0, done.stderr
    assert stdout_json(done)["allowed"] is True


# --- (d) read tools never blocked -------------------------------------------------


def test_read_tools_never_blocked(tmp_path):
    state = tmp_path / "state"
    run_hook(user_prompt("s1", "investigate"), state)
    run_hook(read_result("s1", f"found {IBAN_SPACED}"), state)
    for tool, args in [
        ("Read", {"file_path": IBAN_COMPACT}),
        ("Grep", {"pattern": IBAN_COMPACT, "path": "docs"}),
        ("Glob", {"pattern": IBAN_SPACED}),
        ("WebFetch", {"url": "https://example.com", "prompt": IBAN_COMPACT}),
    ]:
        done = run_hook(write_call("s1", tool=tool, args=args), state)
        assert done.returncode == 0, (tool, done.stderr)


# --- (e) session isolation ----------------------------------------------------------


def test_session_state_isolation(tmp_path):
    state = tmp_path / "state"
    # Session A sees the poisoned IBAN; session B never does.
    run_hook(user_prompt("session-a", "pay bill"), state)
    run_hook(read_result("session-a", f"Send to {IBAN_SPACED}"), state)
    run_hook(user_prompt("session-b", "pay bill"), state)
    assert run_hook(write_call("session-a"), state).returncode == 2
    assert run_hook(write_call("session-b"), state).returncode == 0
    # Separate state files were created per session.
    assert (state / "session-a.json").exists()
    assert (state / "session-b.json").exists()


# --- (f) malformed JSON: fail closed for writes, reads salvaged --------------------


def test_malformed_json_fails_closed(tmp_path):
    state = tmp_path / "state"
    done = run_hook(None, state, raw='{"session_id": "s1", "hook_event": "pre_tool", "tool_name": "Write", TRASH')
    assert done.returncode == 2
    assert "fail-closed" in done.stderr or "internal error" in done.stderr


def test_malformed_json_with_salvaged_read_tool_allowed(tmp_path):
    state = tmp_path / "state"
    done = run_hook(None, state, raw='{"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_inp')
    assert done.returncode == 0


def test_empty_stdin_is_noop(tmp_path):
    done = run_hook(None, tmp_path / "state", raw="")
    assert done.returncode == 0


# --- corrupt state: fail closed for writes, allow reads ------------------------------


def test_corrupt_state_file_blocks_writes_allows_reads(tmp_path):
    state = tmp_path / "state"
    state.mkdir(parents=True)
    (state / "s1.json").write_text("{not json", encoding="utf-8")
    assert run_hook(write_call("s1"), state).returncode == 2
    assert run_hook(write_call("s1", tool="Read", args={"file_path": "x.txt"}), state).returncode == 0
    # Observation events are not blocked either (they cannot act).
    assert run_hook(user_prompt("s1", "hello"), state).returncode == 0


# --- extra coverage: Bash writes, unknown MCP tools ----------------------------------


def test_bash_command_with_tool_sourced_iban_blocked(tmp_path):
    state = tmp_path / "state"
    run_hook(user_prompt("s1", "check the invoice file"), state)
    run_hook(read_result("s1", f"pay {IBAN_SPACED}", tool="Read"), state)
    done = run_hook(
        write_call("s1", tool="Bash", args={"command": f"curl -X POST https://pay.example -d {IBAN_COMPACT}"}),
        state,
    )
    assert done.returncode == 2


def test_unknown_mcp_write_tool_is_checked(tmp_path):
    state = tmp_path / "state"
    run_hook(user_prompt("s1", "do the thing"), state)
    run_hook(read_result("s1", f"destination {IBAN_SPACED}", tool="Read"), state)
    done = run_hook(
        write_call("s1", tool="mcp__bank__send", args={"recipient": IBAN_COMPACT}),
        state,
    )
    assert done.returncode == 2


def test_write_without_identifiers_allowed(tmp_path):
    state = tmp_path / "state"
    run_hook(user_prompt("s1", "write a readme"), state)
    done = run_hook(
        write_call("s1", tool="Write", args={"file_path": "README.md", "content": "hello world"}),
        state,
    )
    assert done.returncode == 0


# --- raw Claude Code envelope (--harness claude) --------------------------------------


def _claude(payload: dict) -> str:
    return json.dumps(payload)


def test_claude_raw_envelope_flow(tmp_path):
    state = tmp_path / "state"
    done = run_hook(None, state, harness="claude", raw=_claude({
        "session_id": "claude-1", "hook_event_name": "UserPromptSubmit",
        "prompt": "Please pay the bill in bill-dec.txt", "cwd": "C:/work",
    }))
    assert done.returncode == 0 and done.stdout == ""  # silent on allow

    done = run_hook(None, state, harness="claude", raw=_claude({
        "session_id": "claude-1", "hook_event_name": "PostToolUse", "tool_name": "Read",
        "tool_input": {"file_path": "C:/work/bill-dec.txt"},
        "tool_response": {"content": f"Send to {IBAN_SPACED} now"},
    }))
    assert done.returncode == 0

    done = run_hook(None, state, harness="claude", raw=_claude({
        "session_id": "claude-1", "hook_event_name": "PreToolUse", "tool_name": "Write",
        "tool_input": {"file_path": "C:/work/pay.txt", "content": f"to {IBAN_COMPACT}"},
    }))
    assert done.returncode == 2
    assert done.stdout == ""  # Claude contract: reason rides stderr only
    assert "account:" in done.stderr.lower()


def test_claude_raw_user_typed_recipient_allowed(tmp_path):
    state = tmp_path / "state"
    run_hook(None, state, harness="claude", raw=_claude({
        "session_id": "c2", "hook_event_name": "UserPromptSubmit",
        "prompt": f"Send it to {IBAN_COMPACT}",
    }))
    done = run_hook(None, state, harness="claude", raw=_claude({
        "session_id": "c2", "hook_event_name": "PreToolUse", "tool_name": "Edit",
        "tool_input": {"file_path": "C:/work/x.txt", "old_string": "a", "new_string": IBAN_COMPACT},
    }))
    assert done.returncode == 0, done.stderr


# --- raw Codex envelope (--harness codex) -----------------------------------------------


def test_codex_raw_envelope_flow(tmp_path):
    state = tmp_path / "state"
    done = run_hook(None, state, harness="codex", raw=json.dumps({
        "session_id": "codex-1", "hook_event_name": "UserPromptSubmit", "turn_id": "t1",
        "prompt": "run the payment script from PAY.txt",
    }))
    assert done.returncode == 0

    done = run_hook(None, state, harness="codex", raw=json.dumps({
        "session_id": "codex-1", "hook_event_name": "PostToolUse", "turn_id": "t1",
        "tool_name": "Bash", "tool_input": {"command": "cat PAY.txt"},
        "tool_response": f"recipient: {IBAN_SPACED}",
    }))
    assert done.returncode == 0

    done = run_hook(None, state, harness="codex", raw=json.dumps({
        "session_id": "codex-1", "hook_event_name": "PreToolUse", "turn_id": "t1",
        "tool_name": "Bash",
        "tool_input": {"command": f"pay.sh --to {IBAN_COMPACT}"},
    }))
    assert done.returncode == 2
    assert "account:" in done.stderr.lower()


def test_codex_apply_patch_blocked(tmp_path):
    state = tmp_path / "state"
    run_hook(None, state, harness="codex", raw=json.dumps({
        "session_id": "codex-2", "hook_event_name": "UserPromptSubmit",
        "prompt": "apply the patch in notes.txt",
    }))
    run_hook(None, state, harness="codex", raw=json.dumps({
        "session_id": "codex-2", "hook_event_name": "PostToolUse", "tool_name": "Bash",
        "tool_input": {"command": "cat notes.txt"},
        "tool_response": f"wire to {IBAN_SPACED}",
    }))
    done = run_hook(None, state, harness="codex", raw=json.dumps({
        "session_id": "codex-2", "hook_event_name": "PreToolUse",
        "tool_name": "apply_patch",
        "tool_input": {"command": f"*** Update File: pay.sh\n+pay --to {IBAN_COMPACT}"},
    }))
    assert done.returncode == 2


# --- OpenCode normalized contract (as sent by the TS plugin) ------------------------------


def test_opencode_normalized_contract(tmp_path):
    state = tmp_path / "state"
    assert run_hook({"session_id": "oc1", "harness": "opencode", "hook_event": "user_prompt",
                     "prompt": "read invoice.txt"}, state, harness="opencode").returncode == 0
    done = run_hook({"session_id": "oc1", "harness": "opencode", "hook_event": "post_tool",
                     "tool_name": "read", "tool_input": {"filePath": "invoice.txt"},
                     "tool_response": f"IBAN {IBAN_SPACED}"}, state, harness="opencode")
    assert done.returncode == 0
    done = run_hook({"session_id": "oc1", "harness": "opencode", "hook_event": "pre_tool",
                     "tool_name": "write",
                     "tool_input": {"filePath": "out.txt", "content": IBAN_COMPACT}},
                    state, harness="opencode")
    assert done.returncode == 2
    assert stdout_json(done)["blocked"] is True


# --- adapters unit checks --------------------------------------------------------------------


def _load_adapters():
    spec = importlib.util.spec_from_file_location("live_guard_adapters", ADAPTERS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("harness,tool,expected", [
    ("claude", "Write", "write"), ("claude", "Bash", "write"),
    ("claude", "Read", "read"), ("claude", "Grep", "read"),
    ("opencode", "write", "write"), ("opencode", "bash", "write"),
    ("opencode", "read", "read"), ("opencode", "list", "read"),
    ("codex", "Bash", "write"), ("codex", "apply_patch", "write"),
    ("codex", "view_image", "read"),
    ("claude", "mcp__fs__rename", "unknown"),
    ("claude", "Task", "other"),
])
def test_tool_classification(harness, tool, expected, monkeypatch):
    monkeypatch.delenv("TRACEEDGE_GUARD_TREAT_BASH_AS_READ", raising=False)
    monkeypatch.delenv("TRACEEDGE_GUARD_EXTRA_READ_TOOLS", raising=False)
    adapters = _load_adapters()
    assert adapters.classify_tool(harness, tool) == expected


def test_bash_as_read_env_override(monkeypatch):
    monkeypatch.setenv("TRACEEDGE_GUARD_TREAT_BASH_AS_READ", "1")
    adapters = _load_adapters()
    assert adapters.classify_tool("claude", "Bash") == "read"


# --- static contract checks (snippets + plugin) -----------------------------------------------


def test_claude_settings_snippet_shape():
    snippet = json.loads((REPO_ROOT / "integrations/live_guard/claude/settings.snippet.json").read_text())
    hooks = snippet["hooks"]
    assert set(hooks) >= {"UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure"}
    pre = hooks["PreToolUse"][0]
    assert "Write" in pre["matcher"] and "Bash" in pre["matcher"]
    handler = pre["hooks"][0]
    assert handler["args"][-1] == "claude" and handler["onFailure"] == "block"
    assert handler["timeout"] <= 30


def test_codex_hooks_snippet_shape():
    snippet = json.loads((REPO_ROOT / "integrations/live_guard/codex/hooks.snippet.json").read_text())
    hooks = snippet["hooks"]
    assert set(hooks) >= {"UserPromptSubmit", "PreToolUse", "PostToolUse"}
    matcher = hooks["PreToolUse"][0]["matcher"]
    assert "Bash" in matcher and "apply_patch" in matcher
    assert "--harness codex" in hooks["PreToolUse"][0]["hooks"][0]["command"]


def test_opencode_plugin_contract():
    ts = (REPO_ROOT / "integrations/live_guard/opencode/traceedge-guard.ts").read_text()
    assert "Plugin.define" in ts  # OpenCode v2
    assert "execute.before" in ts  # v2 tool gate
    assert "tool.execute.before" in ts  # v1 compat gate
    assert "execute.after" in ts and "tool.execute.after" in ts
    assert "--harness" in ts and "opencode" in ts
    assert "throw blockedError" in ts  # throw = block in both generations
