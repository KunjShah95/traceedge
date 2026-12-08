import subprocess
import sys

from traceedge.agents import run_agent_demo


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "traceedge.cli", *args],
        capture_output=True,
        text=True,
        cwd=".",
    )


def test_cli_doctor():
    result = run_cli("doctor")
    assert result.returncode == 0
    assert "traceedge" in result.stdout
    assert "fault types" in result.stdout


def test_cli_demo_on_real_custom_agent(tmp_path):
    db = tmp_path / "agent.db"
    result = run_cli("demo", "--db", str(db), "--fault", "timeout", "--seed", "42")
    assert result.returncode == 0
    assert "unsupported_success_claim" in result.stdout
    assert "tool_fault" in result.stdout
    assert "fail" in result.stdout


def test_cli_inject():
    result = run_cli("inject", "--fault", "rate_limit")
    assert result.returncode == 0
    assert "RateLimitError" in result.stdout


def test_run_agent_demo_returns_report(tmp_path):
    report = run_agent_demo(str(tmp_path / "agent.db"), fault="timeout")
    assert report["false_success"] is True
    assert report["failure_class"] == "tool_fault"
    assert report["certificate_verified"] is True
    assert report["counterfactual_flipped"] is True


def test_cli_ground_gates_on_unsupported_success(tmp_path):
    import json

    trajectory = [{
        "task_id": 0, "trial": 0, "reward": 0.0, "info": {},
        "traj": [
            {"role": "user", "content": "book it"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "function": {"name": "book_reservation", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "Error: payment declined"},
            {"role": "assistant", "content": "Your reservation has been booked."},
        ],
    }]
    path = tmp_path / "runs.json"
    path.write_text(json.dumps(trajectory), encoding="utf-8")
    out = tmp_path / "report.json"

    result = run_cli("ground", str(path), "--out", str(out))
    assert result.returncode == 2
    assert "unsupported_success_claim" in result.stdout
    assert json.loads(out.read_text())[0]["audits"][0]["verdict"] == "write_failed"

    assert run_cli("ground", str(path), "--fail-on", "").returncode == 0
