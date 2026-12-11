#!/usr/bin/env python3
"""Install the completion-ping skill, OpenCode plugin and Claude Code hooks.

Dry-run by default: nothing is written unless --apply is passed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_TEMPLATE = SKILL_ROOT / "hooks" / "opencode-plugin.ts"
CLAUDE_EXAMPLE = SKILL_ROOT / "hooks" / "claude-code.settings.example.json"
EVENTS = ("Stop", "SubagentStop")


def render(text: str, python: str, ping: str) -> str:
    return text.replace("__PYTHON__", python).replace("__PING__", ping)


def install_skill(opencode_home: Path, apply: bool) -> list[str]:
    destination = opencode_home / "skills" / "agent-completion-ping"
    actions = [f"copy skill -> {destination}"]
    if apply:
        shutil.copytree(
            SKILL_ROOT,
            destination,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "evals"),
        )
    return actions


def install_plugin(opencode_home: Path, python: str, ping: str, apply: bool) -> list[str]:
    destination = opencode_home / "plugins" / "agent-completion-ping.ts"
    actions = [f"write OpenCode plugin -> {destination}"]
    if apply:
        destination.parent.mkdir(parents=True, exist_ok=True)
        content = render(PLUGIN_TEMPLATE.read_text(encoding="utf-8"), python, ping)
        destination.write_text(content, encoding="utf-8")
    return actions


def install_claude_hooks(
    claude_home: Path, python: str, ping: str, apply: bool
) -> list[str]:
    settings_path = claude_home / "settings.json"
    actions = [f"merge Stop/SubagentStop hooks -> {settings_path}"]
    if not apply:
        return actions

    claude_home.mkdir(parents=True, exist_ok=True)
    settings: dict = {}
    if settings_path.exists():
        settings = json.loads(settings_path.read_text(encoding="utf-8") or "{}")
        backup = settings_path.with_suffix(".json.bak")
        shutil.copy2(settings_path, backup)
        actions.append(f"backup -> {backup}")

    hooks = settings.setdefault("hooks", {})
    for event in EVENTS:
        groups = hooks.setdefault(event, [])
        handler = {
            "type": "command",
            "command": python,
            "args": [
                ping,
                "--agent",
                "claude-code",
                "--event",
                event,
                "--dedupe-seconds",
                "3",
            ],
        }
        already = any(
            isinstance(existing, dict)
            and existing.get("command") == python
            and ping in (existing.get("args") or [])
            for group in groups
            if isinstance(group, dict)
            for existing in group.get("hooks", [])
        )
        if already:
            actions.append(f"{event} hook already present")
            continue
        groups.append({"hooks": [handler]})
        actions.append(f"added {event} hook")

    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="actually write changes")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--opencode-home", default=str(Path.home() / ".config" / "opencode"))
    parser.add_argument("--claude-home", default=str(Path.home() / ".claude"))
    parser.add_argument("--skip-opencode", action="store_true")
    parser.add_argument("--skip-claude", action="store_true")
    args = parser.parse_args(argv)

    python = str(Path(args.python))
    opencode_home = Path(args.opencode_home)
    claude_home = Path(args.claude_home)
    ping = str(opencode_home / "skills" / "agent-completion-ping" / "scripts" / "ping.py")

    actions: list[str] = []
    if not args.skip_opencode:
        actions += install_skill(opencode_home, args.apply)
        actions += install_plugin(opencode_home, python, ping, args.apply)
    if not args.skip_claude:
        actions += install_claude_hooks(claude_home, python, ping, args.apply)

    mode = "APPLIED" if args.apply else "DRY-RUN (pass --apply to write)"
    print(f"agent-completion-ping - {mode}")
    print(f"python: {python}")
    for action in actions:
        print(f"  - {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
