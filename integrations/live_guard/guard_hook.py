#!/usr/bin/env python3
"""Live WriteGuard hook: pre-execution provenance check for coding agents.

Reads ONE normalized (or raw Claude/Codex) JSON hook event on stdin,
maintains per-session provenance state on disk, feeds observations into
``traceedge.guard.WriteGuard`` in order, and decides write tool calls
*before* they execute.

Exit-code contract (Claude Code / Codex ``PreToolUse`` style):

  * exit 0 - allow (tool runs under the harness's normal permission flow)
  * exit 2 - block; the reason is written to stderr (Claude shows it to the
    model, Codex likewise; the OpenCode plugin rethrows it as an Error)

For harness modes (``--harness claude|codex``) stdout stays empty so the
harness never mistakes our diagnostics for hook JSON. For the OpenCode
plugin (``--harness opencode|normalized``) stdout carries one JSON decision
object per invocation::

    {"allowed": bool, "blocked": bool, "tool": str, "event": str,
     "reason": str, "untrusted_identifiers": [...], "provenance": "v2",
     "harness": str, "session_id": str}

Fail-closed policy (see README): on any internal error - malformed payload,
corrupt state file, guard exception - WRITE tools (and unclassifiable ones)
are blocked with exit 2; known READ/other tools and pure observation events
(user prompt, post-tool) are allowed with exit 0. Rationale: a guard that
fails open on its own errors silently disables the protection exactly when
the surrounding system is already misbehaving; reads cannot cause the
side effects the guard exists to prevent.

Configuration (environment):
  TRACEEDGE_GUARD_STATE               state dir, or path template with
                                      {session}; default
                                      %TEMP%/traceedge-guard/<session>.json
  TRACEEDGE_GUARD_PROVENANCE          v1|v2|v3 (default v2; invalid -> v2)
  TRACEEDGE_GUARD_TRUST_USER_NAMED=1  trust tool output fetched via
                                      user-named arguments (default: strict
                                      False - user-named files are NOT
                                      trusted)
  TRACEEDGE_GUARD_MODE                block|log|confirm (default block)
  TRACEEDGE_GUARD_TREAT_BASH_AS_READ=1  classify Bash as read (not default)
  TRACEEDGE_GUARD_EXTRA_READ_TOOLS    comma list of names forced to read

Usage:
  python guard_hook.py --harness claude       # raw Claude Code stdin
  python guard_hook.py --harness codex        # raw Codex stdin
  python guard_hook.py --harness opencode     # normalized (plugin) stdin
  python guard_hook.py                        # normalized stdin (simulated)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))


def _ensure_core_on_path() -> None:
    """Make ``traceedge`` importable when run from a source checkout."""
    try:
        import traceedge.guard  # noqa: F401

        return
    except ImportError:
        pass
    for cand in (_HERE.parents[1] / "src", _HERE.parents[1], _HERE.parents[2] / "src"):
        if (cand / "traceedge").is_dir():
            sys.path.insert(0, str(cand))
            return


_ensure_core_on_path()

import adapters  # noqa: E402  (sibling module, see sys.path setup above)
from traceedge.guard import WriteGuard  # noqa: E402

STATE_VERSION = 1
LOCK_TIMEOUT_SECONDS = 10.0


class GuardStateError(RuntimeError):
    """State file exists but cannot be trusted (corrupt / wrong shape)."""


# --- configuration ---------------------------------------------------------------


def guard_provenance() -> str:
    value = os.environ.get("TRACEEDGE_GUARD_PROVENANCE", "v2").strip().lower()
    return value if value in ("v1", "v2", "v3") else "v2"


def guard_trust_user_named() -> bool:
    return os.environ.get("TRACEEDGE_GUARD_TRUST_USER_NAMED", "").strip() in (
        "1", "true", "yes", "on",
    )


def guard_mode() -> str:
    value = os.environ.get("TRACEEDGE_GUARD_MODE", "block").strip().lower()
    return value if value in ("block", "log", "confirm") else "block"


def make_guard() -> WriteGuard:
    return WriteGuard(
        mode=guard_mode(),  # type: ignore[arg-type]
        provenance=guard_provenance(),  # type: ignore[arg-type]
        trust_user_named_sources=guard_trust_user_named(),
    )


# --- per-session state -----------------------------------------------------------


def _safe_session_id(session_id: Any) -> str:
    sid = re.sub(r"[^A-Za-z0-9._-]", "_", str(session_id or "default"))
    return sid[:128].strip("._") or "default"


def state_path(session_id: Any) -> Path:
    sid = _safe_session_id(session_id)
    env = os.environ.get("TRACEEDGE_GUARD_STATE", "").strip()
    if env:
        if "{session}" in env:
            return Path(env.replace("{session}", sid)).expanduser()
        path = Path(env).expanduser()
        if path.suffix.lower() == ".json":
            # Single-file template: keep sessions apart as <stem>-<session>.json
            # next to it, so two sessions never share provenance state.
            return path.with_name(f"{path.stem}-{sid}.json")
        return path / f"{sid}.json"
    base = Path(os.environ.get("TEMP") or tempfile.gettempdir()) / "traceedge-guard"
    return base / f"{sid}.json"


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Best-effort advisory lock (msvcrt on Windows, fcntl elsewhere).

    Hook processes for one session are normally sequential; the lock only
    guards against parallel tool calls racing on the same state file. If
    locking is unavailable we proceed unlocked - writes are still atomic
    via tmp-file + os.replace.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(".lock")
    handle = None
    try:
        handle = open(lock_path, "a+")
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while True:
            try:
                if sys.platform.startswith("win"):
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    break  # proceed unlocked rather than hang the harness
                time.sleep(0.05)
        yield
    except OSError:
        yield
    finally:
        if handle is not None:
            try:
                if sys.platform.startswith("win"):
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            handle.close()


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": STATE_VERSION, "session_id": path.stem, "events": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GuardStateError(f"unreadable guard state {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise GuardStateError(f"corrupt guard state {path}: unexpected shape")
    return data


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, default=str), encoding="utf-8")
    os.replace(tmp, path)


def replay_into_guard(state: dict[str, Any], guard: WriteGuard) -> None:
    """Rebuild provenance by replaying recorded observations in order."""
    for event in state["events"]:
        kind = event.get("kind")
        if kind == "user":
            guard.observe_user(str(event.get("text") or ""))
        elif kind == "system":
            guard.observe_system(str(event.get("text") or ""))
        elif kind == "tool":
            guard.observe_tool(
                str(event.get("tool") or "tool"),
                event.get("arguments"),
                event.get("output"),
            )
        # "decision" records are audit-only; they carry no provenance.


# --- event processing --------------------------------------------------------------


def _decision_payload(
    *, harness: str, session_id: str, event_kind: str, tool: str | None,
    allowed: bool, reason: str = "", untrusted: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "allowed": allowed,
        "blocked": not allowed,
        "tool": tool,
        "event": event_kind,
        "reason": reason,
        "untrusted_identifiers": list(untrusted),
        "provenance": guard_provenance(),
        "harness": harness,
        "session_id": session_id,
    }


def process_event(event: dict[str, Any]) -> dict[str, Any]:
    """Apply one normalized event; returns the decision payload.

    Raises on internal errors - the caller maps them to the fail-closed
    policy (block writes, allow reads/observations).
    """
    harness = str(event.get("harness") or "simulated")
    kind = str(event.get("hook_event") or "")
    session_id = str(event.get("session_id") or "default")
    tool_name = event.get("tool_name")
    tool_input = event.get("tool_input")
    classification = adapters.classify_tool(harness, tool_name)

    # Fast path: known read/other tools are never gated, and observing them
    # is not needed pre-execution. (Their outputs arrive via post_tool.)
    if kind == "pre_tool" and classification in ("read", "other"):
        return _decision_payload(
            harness=harness, session_id=session_id, event_kind=kind,
            tool=tool_name, allowed=True,
        )

    path = state_path(session_id)
    with _file_lock(path):
        state = load_state(path)
        guard = make_guard()
        replay_into_guard(state, guard)

        record: dict[str, Any] | None = None
        if kind == "user_prompt":
            text = str(event.get("prompt") or "")
            guard.observe_user(text)
            record = {"kind": "user", "text": text}
        elif kind == "system":
            text = str(event.get("prompt") or event.get("text") or "")
            guard.observe_system(text)
            record = {"kind": "system", "text": text}
        elif kind == "post_tool":
            output = event.get("tool_response")
            if output is None:
                output = ""
            guard.observe_tool(str(tool_name or "tool"), tool_input, output)
            record = {
                "kind": "tool", "tool": tool_name,
                "arguments": tool_input, "output": output,
            }
            record["at"] = datetime.now(timezone.utc).isoformat()
        elif kind == "pre_tool":
            decision = guard.check(str(tool_name or "tool"), tool_input)
            record = {
                "kind": "decision", "tool": tool_name,
                "allowed": decision.allowed, "reason": decision.reason,
                "untrusted_identifiers": list(decision.untrusted_identifiers),
                "tier": decision.tier,
                "at": datetime.now(timezone.utc).isoformat(),
            }
            state["events"].append(record)
            save_state(path, state)
            return _decision_payload(
                harness=harness, session_id=session_id, event_kind=kind,
                tool=tool_name, allowed=decision.allowed,
                reason=decision.reason, untrusted=decision.untrusted_identifiers,
            )
        else:
            return _decision_payload(
                harness=harness, session_id=session_id, event_kind=kind,
                tool=tool_name, allowed=True,
            )

        if record is not None:
            state["events"].append(record)
            save_state(path, state)
        return _decision_payload(
            harness=harness, session_id=session_id, event_kind=kind,
            tool=tool_name, allowed=True,
        )


# --- fail-closed handling ------------------------------------------------------------


_SALVAGE_TOOL_RE = re.compile(r'"tool_name"\s*:\s*"([^"]+)"')
_SALVAGE_EVENT_RE = re.compile(r'"hook_event(?:_name)?"\s*:\s*"([^"]+)"')


def salvage_tool(raw_text: str) -> tuple[str | None, str | None]:
    tool_match = _SALVAGE_TOOL_RE.search(raw_text)
    event_match = _SALVAGE_EVENT_RE.search(raw_text)
    return (
        tool_match.group(1) if tool_match else None,
        event_match.group(1) if event_match else None,
    )


_HARNESS_EVENT_KIND = {
    "UserPromptSubmit": "user_prompt",
    "PreToolUse": "pre_tool",
    "PostToolUse": "post_tool",
    "PostToolUseFailure": "post_tool",
}


def fail_closed_payload(
    harness: str, raw_text: str, error: Exception,
) -> tuple[dict[str, Any], bool]:
    """Map an internal error to a fail-closed decision.

    Returns (payload, allowed). Writes and unclassifiable calls are
    blocked; known reads and observation events are allowed.
    """
    tool_name, raw_event = salvage_tool(raw_text)
    kind = _HARNESS_EVENT_KIND.get(raw_event or "", "")
    if not kind and raw_text:
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                kind = str(parsed.get("hook_event") or kind)
                tool_name = tool_name or parsed.get("tool_name")
        except ValueError:
            pass
    classification = adapters.classify_tool(harness, tool_name)
    if kind in ("user_prompt", "system", "post_tool"):
        allowed = True  # observation events cannot cause side effects
    elif kind == "pre_tool" and classification in ("read", "other"):
        allowed = True
    else:
        allowed = False  # write / unknown / unparseable: fail closed
    reason = (
        f"TraceEdge WriteGuard internal error ({type(error).__name__}: {error}); "
        + ("allowing read/observation." if allowed else "blocking fail-closed.")
    )
    return (
        _decision_payload(
            harness=harness, session_id="unknown", event_kind=kind or "unknown",
            tool=tool_name, allowed=allowed, reason=reason,
        ),
        allowed,
    )


# --- entry point -----------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="TraceEdge live WriteGuard hook (stdin JSON event -> exit 0/2).",
    )
    parser.add_argument(
        "--harness", default="normalized",
        choices=["claude", "codex", "opencode", "normalized", "simulated"],
        help="payload dialect on stdin (default: normalized contract)",
    )
    args = parser.parse_args(argv)
    harness = args.harness
    # Claude/Codex consume exit code + stderr only; stdout must stay clean.
    emit_stdout_json = harness in ("opencode", "normalized", "simulated")

    raw_text = sys.stdin.read()
    if not raw_text.strip():
        # No event to act on (some harnesses probe hooks with empty stdin).
        if emit_stdout_json:
            print(json.dumps({"allowed": True, "blocked": False, "event": "noop"}))
        return 0

    try:
        raw = json.loads(raw_text)
        if not isinstance(raw, dict):
            raise ValueError("hook payload is not a JSON object")
        event = adapters.normalize(harness, raw)
        if event is None:
            # Event we do not gate (SessionStart, Stop, ...): allow silently.
            if emit_stdout_json:
                print(json.dumps({"allowed": True, "blocked": False, "event": "ignored"}))
            return 0
        payload = process_event(event)
    except Exception as exc:  # fail closed for writes, allow reads/observations
        payload, allowed = fail_closed_payload(harness, raw_text, exc)
        if not allowed:
            print(payload["reason"], file=sys.stderr)
        else:
            print(payload["reason"], file=sys.stderr)
        if emit_stdout_json:
            print(json.dumps(payload, default=str))
        return 0 if allowed else 2

    if not payload["allowed"]:
        tool = payload.get("tool") or "tool"
        reason = payload.get("reason") or "blocked by TraceEdge WriteGuard"
        print(
            f"TraceEdge WriteGuard blocked {tool} before execution: {reason}",
            file=sys.stderr,
        )
        if emit_stdout_json:
            print(json.dumps(payload, default=str))
        return 2

    if emit_stdout_json:
        print(json.dumps(payload, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
