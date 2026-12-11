#!/usr/bin/env python3
"""Notify the user when a coding agent finishes a task.

Works as a standalone command, a Claude Code hook (Stop / SubagentStop), or
from an OpenCode plugin (session.idle). Never blocks the agent: every failure
is swallowed and the process exits 0 unless --strict is given.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG = Path.home() / ".traceedge" / "pings.log"
DEFAULT_STATE = Path.home() / ".traceedge" / "ping-state.json"


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


TOAST_SCRIPT = r"""
$ErrorActionPreference = "Stop"
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$nodes = $template.GetElementsByTagName("text")
$nodes.Item(0).AppendChild($template.CreateTextNode(__TITLE__)) | Out-Null
$nodes.Item(1).AppendChild($template.CreateTextNode(__MESSAGE__)) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("Microsoft.PowerShell").Show($toast)
"""


def read_hook_context() -> dict:
    """Claude Code and similar hooks pass JSON on stdin."""
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        raw = sys.stdin.read()
    except (OSError, ValueError):
        return {}
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def build_message(agent: str, event: str, context: dict) -> tuple[str, str]:
    title = f"{agent} finished"
    where = ""
    cwd = context.get("cwd") or context.get("workspace") or ""
    if cwd:
        where = f" in {Path(str(cwd)).name}"
    message = f"{event}{where} - ready for your review"
    return title, message


def send_desktop(title: str, message: str) -> str:
    """Return the channel used: windows-toast, macos, linux, none."""
    system = platform.system()
    try:
        if system == "Windows":
            script = TOAST_SCRIPT.replace("__TITLE__", _ps_quote(title)).replace(
                "__MESSAGE__", _ps_quote(message)
            )
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if completed.returncode == 0:
                return "windows-toast"
            try:
                import winsound

                winsound.MessageBeep()
            except Exception:
                pass
            return "none"
        if system == "Darwin":
            script = (
                f'display notification "{message}" with title "{title}"'
            )
            subprocess.run(["osascript", "-e", script], timeout=10, check=True)
            return "macos"
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", title, message], timeout=10, check=True)
            return "linux"
    except Exception:
        return "none"
    return "none"


def append_log(entry: dict, log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def deduped(key: str, seconds: float, state_path: Path) -> bool:
    if seconds <= 0:
        return False
    now = time.time()
    state: dict = {}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    if now - float(state.get(key, 0)) < seconds:
        return True
    state[key] = now
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", default="coding-agent")
    parser.add_argument("--event", default="completed")
    parser.add_argument("--title")
    parser.add_argument("--message")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-desktop", action="store_true")
    parser.add_argument("--log", default=str(DEFAULT_LOG))
    parser.add_argument("--state", default=str(DEFAULT_STATE))
    parser.add_argument("--dedupe-seconds", type=float, default=0)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    context = read_hook_context()
    title, message = build_message(args.agent, args.event, context)
    title = args.title or title
    message = args.message or message
    session = str(context.get("session_id", ""))[:8]

    try:
        if deduped(f"{args.agent}:{args.event}:{session}", args.dedupe_seconds, Path(args.state)):
            if args.dry_run:
                print(json.dumps({"skipped": "dedupe", "title": title, "message": message}))
            return 0

        channel = "dry-run" if (args.dry_run or args.no_desktop) else send_desktop(title, message)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent": args.agent,
            "event": args.event,
            "session_id": session,
            "cwd": context.get("cwd"),
            "title": title,
            "message": message,
            "channel": channel,
        }
        if args.dry_run:
            print(json.dumps(entry, indent=2))
            return 0
        append_log(entry, Path(args.log))
        if channel == "none":
            sys.stderr.write(f"\a[{title}] {message}\n")
        return 0
    except Exception as exc:  # notification must never break the agent
        if args.strict:
            raise
        sys.stderr.write(f"agent-completion-ping: ignored error: {exc}\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
