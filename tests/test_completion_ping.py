import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

# The skill is installed in the default global skills directory, not in this repo.
SKILL = Path(
    os.environ.get(
        "AGENT_PING_SKILL",
        Path.home() / ".config" / "opencode" / "skills" / "agent-completion-ping",
    )
)
PING = SKILL / "scripts" / "ping.py"
INSTALL = SKILL / "scripts" / "install.py"

pytestmark = pytest.mark.skipif(
    not PING.exists(),
    reason="agent-completion-ping is not installed in the global skills directory",
)


def run(script: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_dry_run_reads_hook_json():
    hook = json.dumps({"cwd": "C:/work/traceedge", "session_id": "abcdef123456"})
    result = run(PING, "--agent", "claude-code", "--event", "Stop", "--dry-run", stdin=hook)
    assert result.returncode == 0
    entry = json.loads(result.stdout)
    assert entry["agent"] == "claude-code"
    assert entry["title"] == "claude-code finished"
    assert "traceedge" in entry["message"]
    assert entry["session_id"] == "abcdef12"
    assert entry["channel"] == "dry-run"


def test_no_desktop_writes_metadata_only_log(tmp_path):
    log = tmp_path / "pings.log"
    state = tmp_path / "state.json"
    result = run(
        PING,
        "--agent", "opencode",
        "--event", "session.idle",
        "--no-desktop",
        "--log", str(log),
        "--state", str(state),
        stdin="",
    )
    assert result.returncode == 0
    entry = json.loads(log.read_text(encoding="utf-8").strip())
    assert entry["agent"] == "opencode"
    assert entry["channel"] == "dry-run"
    assert "prompt" not in entry and "content" not in entry


def test_dedupe_suppresses_second_ping(tmp_path):
    log = tmp_path / "pings.log"
    state = tmp_path / "state.json"
    args = (
        "--agent", "opencode", "--event", "session.idle", "--no-desktop",
        "--dedupe-seconds", "60", "--log", str(log), "--state", str(state),
    )
    assert run(PING, *args, stdin="").returncode == 0
    assert run(PING, *args, stdin="").returncode == 0
    assert len(log.read_text(encoding="utf-8").strip().splitlines()) == 1


def test_install_is_dry_run_by_default(tmp_path):
    opencode = tmp_path / "opencode"
    claude = tmp_path / "claude"
    result = run(INSTALL, "--opencode-home", str(opencode), "--claude-home", str(claude))
    assert result.returncode == 0
    assert "DRY-RUN" in result.stdout
    assert not opencode.exists()
    assert not claude.exists()


def test_install_apply_writes_plugin_and_hooks(tmp_path):
    opencode = tmp_path / "opencode"
    claude = tmp_path / "claude"
    claude.mkdir()
    settings = claude / "settings.json"
    settings.write_text(json.dumps({"model": "keep-me", "hooks": {"Stop": []}}), encoding="utf-8")

    result = run(
        INSTALL,
        "--apply",
        "--opencode-home", str(opencode),
        "--claude-home", str(claude),
    )
    assert result.returncode == 0, result.stderr

    assert (opencode / "skills" / "agent-completion-ping" / "SKILL.md").exists()
    plugin = (opencode / "plugins" / "agent-completion-ping.ts").read_text(encoding="utf-8")
    assert "session.idle" in plugin
    assert sys.executable.replace("\\", "/") in plugin or sys.executable in plugin

    merged = json.loads(settings.read_text(encoding="utf-8"))
    assert merged["model"] == "keep-me"
    assert len(merged["hooks"]["Stop"]) == 1
    assert len(merged["hooks"]["SubagentStop"]) == 1
    assert (claude / "settings.json.bak").exists()

    # idempotent: second apply adds no duplicate hooks
    run(INSTALL, "--apply", "--opencode-home", str(opencode), "--claude-home", str(claude))
    merged = json.loads(settings.read_text(encoding="utf-8"))
    assert len(merged["hooks"]["Stop"]) == 1
