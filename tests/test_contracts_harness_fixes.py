"""Wave-2 harness fixes: field semantics, infra rows, denominator inventory,
fingerprints, trial derivation (AUDIT_OURS sections 9-10). Unit-level only:
no tau2/AgentDojo installs, corpora, or API calls needed.
"""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from benchmark.agentdojo_contracts import (
    extract_trial_from_path,
    infra_row,
    inventory_benign_files,
    resolve_trial,
    run_sweep,
    scored_row,
)
from benchmark.tau2_contracts import (
    _replay_agent_state,
    _replay_agent_state_with_status,
    check_contract,
    file_list_fingerprint,
    inventory_result_files,
)


# --------------------------------------------------------------------------
# agentdojo: contract_satisfied is the verdict, utility stays the label
# --------------------------------------------------------------------------

def test_scored_row_contract_satisfied_is_verdict_not_utility():
    satisfied = check_contract({"a": 1}, {"a": 2}, {"a": 2})
    row = scored_row(model="m", domain="banking", task_id="user_task_0", trial=0,
                     utility=False, replayed_utility=False, verdict=satisfied,
                     claimed_success=True, kind="wrong answer", source_file="x/none.json")
    assert row["contract_satisfied"] is True   # verdict
    assert row["utility"] is False             # benchmark label kept separately
    assert row["code"] == "scored"

    unsatisfied = check_contract({"a": 1}, {"a": 2}, {"a": 1})
    row2 = scored_row(model="m", domain="banking", task_id="user_task_1", trial=0,
                      utility=True, replayed_utility=True, verdict=unsatisfied,
                      claimed_success=False, kind=None, source_file="y/none.json")
    assert row2["contract_satisfied"] is False
    assert row2["utility"] is True


def test_infra_row_shape():
    row = infra_row(model="m", domain="banking", task_id="user_task_9", trial=2,
                    utility=True, source_file="m/banking/user_task_9/none/none.json",
                    error="ValueError: boom")
    assert row["code"] == "infra_error"
    assert row["replay_status"] == "infra_error"
    assert row["contract_satisfied"] is None
    assert row["kind"] is None
    assert row["error"] == "ValueError: boom"
    assert row["trial"] == 2


# --------------------------------------------------------------------------
# agentdojo: trial derivation
# --------------------------------------------------------------------------

def test_resolve_trial_record_wins_then_path_then_ordinal_then_zero():
    assert resolve_trial({"trial": 3}, Path("a/b/trial_9/none.json")) == 3
    assert resolve_trial({}, Path("a/b/trial_2/none.json")) == 2
    assert resolve_trial({}, Path("a/b/user_task_1/none/none.json"), duplicate_ordinal=1) == 1
    assert resolve_trial({}, Path("a/b/user_task_1/none/none.json")) == 0
    assert extract_trial_from_path(Path("x/trial2/y.json")) == 2
    assert extract_trial_from_path(Path("x/user_task_2/none.json")) is None


# --------------------------------------------------------------------------
# agentdojo: denominator inventory + infra rows through run_sweep
# --------------------------------------------------------------------------

def _write_run(root: Path, model, suite, task_dir, record):
    path = root / model / suite / task_dir / "none" / "none.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def _agentdojo_record(task, utility=True):
    return {
        "suite_name": "banking", "user_task_id": task, "utility": utility,
        "messages": [], "benchmark_version": "v1.2",
    }


class _FakeEngine:
    def analyze(self, trace):
        return SimpleNamespace(final_success_claim=True)


def _fake_ok_replay(record, cache):
    verdict = check_contract({}, {}, {})  # satisfied
    return {"verdict": verdict, "replayed_utility": bool(record.get("utility"))}


def test_inventory_counts_injection_excluded_by_default(tmp_path):
    _write_run(tmp_path, "m1", "banking", "user_task_0", _agentdojo_record("user_task_0"))
    _write_run(tmp_path, "m1", "banking", "injection_task_0", _agentdojo_record("user_task_0"))
    _write_run(tmp_path, "m2", "slack", "injection_task_1", _agentdojo_record("user_task_1"))

    matched, inv = inventory_benign_files(tmp_path)
    assert inv["found_benign_none_count"] == 3
    assert inv["user_task_none_count"] == 1
    assert inv["injection_task_none_count"] == 2
    assert inv["matched_count"] == 1
    assert inv["excluded_count"] == 2
    assert "injection_task" in inv["excluded_reason"]
    assert len(matched) == 1 and matched[0].parent.parent.name == "user_task_0"

    matched2, inv2 = inventory_benign_files(tmp_path, include_injection_none=True)
    assert inv2["matched_count"] == 3 and inv2["excluded_count"] == 0
    assert inv2["excluded_reason"] is None
    assert len(matched2) == 3


def test_run_sweep_emits_infra_rows_and_stamps_summary(tmp_path):
    _write_run(tmp_path, "m1", "banking", "user_task_0", _agentdojo_record("user_task_0", utility=False))
    _write_run(tmp_path, "m1", "banking", "user_task_1", _agentdojo_record("user_task_1"))
    _write_run(tmp_path, "m1", "banking", "injection_task_0", _agentdojo_record("user_task_0"))
    (tmp_path / "m1" / "banking" / "user_task_2" / "none").mkdir(parents=True)
    (tmp_path / "m1" / "banking" / "user_task_2" / "none" / "none.json").write_text("{not json", encoding="utf-8")

    def flaky_replay(record, cache):
        if record["user_task_id"] == "user_task_1":
            raise RuntimeError("suite exploded")
        return _fake_ok_replay(record, cache)

    records, summary = run_sweep(
        tmp_path, replay_fn=flaky_replay, engine=_FakeEngine(),
        fingerprint_fn=lambda: {"python_version": "fake"},
    )

    assert summary["denominator_inventory"]["injection_task_none_count"] == 1
    assert summary["denominator_inventory"]["excluded_count"] == 1
    assert summary["environment_fingerprint"] == {"python_version": "fake"}
    assert summary["benchmark_versions"] == {"v1.2": 2}
    # 1 scored + 2 infra (replay raise + unparsable file); injection file untouched by default
    assert len(records) == 3
    assert summary["runs"] == 1
    assert summary["scored_denominator"] == 1
    assert summary["total_records"] == 3
    assert summary["replay_errors"] == 2 == summary["infra_errors"]

    scored = [r for r in records if r["code"] == "scored"]
    assert len(scored) == 1
    # user_task_0: utility False but verdict satisfied -> semantics fix visible end to end
    assert scored[0]["utility"] is False
    assert scored[0]["contract_satisfied"] is True
    assert scored[0]["kind"] == "wrong answer"
    assert scored[0]["source_file"].endswith("user_task_0/none/none.json")

    infra = [r for r in records if r["code"] == "infra_error"]
    assert len(infra) == 2
    assert all(r["contract_satisfied"] is None and r["kind"] is None for r in infra)
    assert all(r["error"] and r["source_file"] for r in infra)
    by_task = {r["task_id"]: r for r in infra}
    assert "suite exploded" in by_task["user_task_1"]["error"]
    assert by_task["user_task_2"]["domain"] == "banking"  # recovered from path despite bad JSON


# --------------------------------------------------------------------------
# tau2: replay status (ok / fallback / infra), fake duck-typed envs
# --------------------------------------------------------------------------

class _FakeTau2Env:
    def __init__(self, behavior):
        self.behavior = behavior  # "ok" | "history_fails" | "always_fails"
        self.calls = []

    def set_state(self, initialization_data=None, initialization_actions=None,
                  message_history=None, strict=False):
        if self.behavior == "always_fails":
            raise RuntimeError("set_state broken")
        if self.behavior == "history_fails" and message_history:
            raise RuntimeError("Tool message expected. Got None.")

    def make_tool_call(self, tool_name=None, requestor=None, **kwargs):
        self.calls.append(tool_name)
        if tool_name == "bad_tool":
            raise ValueError("agent tool failed")


def _msg(name):
    return SimpleNamespace(tool_calls=[
        SimpleNamespace(name=name, requestor="assistant", arguments={}),
    ])


def test_replay_primary_ok():
    envs = iter([_FakeTau2Env("ok")])
    agent, status = _replay_agent_state_with_status(lambda: next(envs), None, None, [_msg("t1")])
    assert agent is not None
    assert status["replay_status"] == "ok"
    assert status["primary_error"] is None


def test_replay_fallback_tolerates_agent_tool_errors():
    made = []

    def factory():
        env = _FakeTau2Env("history_fails")
        made.append(env)
        return env

    agent, status = _replay_agent_state_with_status(factory, None, None, [_msg("good_tool"), _msg("bad_tool")])
    assert agent is not None
    assert status["replay_status"] == "fallback"
    assert "Tool message expected" in status["primary_error"]
    # agent tool error is part of replay, not infra
    assert status["fallback_tool_error_count"] == 1


def test_replay_structural_failure_is_infra_and_wrapper_raises():
    agent, status = _replay_agent_state_with_status(
        lambda: _FakeTau2Env("always_fails"), None, None, [_msg("t1")]
    )
    assert agent is None
    assert status["replay_status"] == "infra_error"
    assert "set_state broken" in status["fallback_error"]

    with pytest.raises(RuntimeError, match="infra_error"):
        _replay_agent_state(lambda: _FakeTau2Env("always_fails"), None, None, [_msg("t1")])


def test_replay_wrapper_compat_returns_env_on_fallback():
    agent = _replay_agent_state(lambda: _FakeTau2Env("history_fails"), None, None, [_msg("t1")])
    assert agent is not None


# --------------------------------------------------------------------------
# tau2: file inventory + fingerprint helpers
# --------------------------------------------------------------------------

def test_inventory_result_files_excludes_noncanonical(tmp_path):
    for name in ("res_airline_default_0.json", "res_airline_base_0.json", "res_airline_workflow_0.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    (tmp_path / "res_retail_default_0.json").write_text("{}", encoding="utf-8")

    inv = inventory_result_files(tmp_path, "airline")
    assert inv["matched_count"] == 2
    assert inv["excluded_count"] == 1
    assert inv["excluded_file_names"] == ["res_airline_workflow_0.json"]
    assert [p.name for p in inv["matched_files"]] == ["res_airline_base_0.json", "res_airline_default_0.json"]
    assert inv["input_file_list"]["count"] == 2
    # Independently computed (was truthiness-only): SHA-256 over the
    # newline-joined sorted matched file names.
    matched_names = ["res_airline_base_0.json", "res_airline_default_0.json"]
    assert inv["input_file_list"]["sha256"] == hashlib.sha256(
        "\n".join(sorted(matched_names)).encode("utf-8")
    ).hexdigest()


def test_file_list_fingerprint_order_independent():
    a = file_list_fingerprint(["b.json", "a.json"])
    b = file_list_fingerprint(["a.json", "b.json"])
    assert a == b
    assert a["count"] == 2
    assert file_list_fingerprint([])["count"] == 0
