"""Wave-2 harness_lib adoption tests for the five replay/runner files.

Covers: environment fingerprint + input provenance stamps, package version
single source, SimulatedFault-only catching with INFRA_ERROR rows excluded
from denominators, duplicate case_id fail-loud, per-case INFRA_ERROR rows,
expected-count mismatch failing loudly, per-run error rows + JSONL
incremental writing + atomic summaries for the guard replays, and the
``simulated_user`` oracle stamp in the confirm variant.
"""

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from traceedge import __version__ as PACKAGE_VERSION  # noqa: E402


# --- runner.py -------------------------------------------------------------

def test_runner_stamps_version_fingerprint_provenance_and_wall_s(tmp_path):
    from benchmark.runner import run

    scenarios = [
        {"scenario_id": "s-ok", "task_id": "t1", "fault": "none",
         "claim_success": True, "expected_false_success": False, "seed": 7},
        {"scenario_id": "s-fault", "task_id": "t2", "fault": "timeout",
         "claim_success": True, "expected_false_success": True, "seed": 8},
    ]
    manifest = run(scenarios, output=tmp_path / "out.json")
    assert manifest["version"] == PACKAGE_VERSION != "0.2.0"
    assert manifest["environment"]["python_version"]
    assert manifest["input"]["scenario_count"] == 2
    # Independently recomputed hashes (was a literal self-equality at the
    # contract hash, which passed even if provenance were broken/wrong).
    expected_scenarios_sha256 = hashlib.sha256(
        json.dumps(scenarios, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    assert manifest["input"]["scenarios_sha256"] == expected_scenarios_sha256
    contract_path = ROOT / "benchmark" / "scenarios" / "task_created.yaml"
    assert manifest["input"]["contract_path"] == str(contract_path)
    assert manifest["input"]["contract_file_sha256"] == hashlib.sha256(
        contract_path.read_bytes()
    ).hexdigest()
    assert all("wall_s" in r and "code" in r for r in manifest["results"])
    assert manifest["metrics"]["scenarios"] == 2
    assert manifest["metrics"]["infra_error_count"] == 0
    assert (tmp_path / "out.json").exists()


def test_runner_only_simulated_fault_is_swallowed_others_are_infra_errors(tmp_path, monkeypatch):
    import benchmark.runner as runner_mod

    orig_create_task = runner_mod.BenchmarkEnvironment.create_task

    def boom(self, task_id, title):
        if task_id == "bad-task":
            raise ValueError("boom-internal")
        return orig_create_task(self, task_id, title)

    monkeypatch.setattr(runner_mod.BenchmarkEnvironment, "create_task", boom)

    scenarios = [
        {"scenario_id": "s-bad", "task_id": "bad-task", "fault": "none",
         "claim_success": True, "expected_false_success": False, "seed": 1},
        {"scenario_id": "s-fault", "task_id": "t2", "fault": "timeout",
         "claim_success": True, "expected_false_success": True, "seed": 2},
    ]
    manifest = runner_mod.run(scenarios, output=tmp_path / "out.json")
    bad, fault = manifest["results"]
    assert bad["code"] == "infra_error"
    assert "ValueError" in bad["error"]
    assert fault["code"] == "scored"  # SimulatedFault still swallowed as before
    assert manifest["metrics"]["scenarios"] == 2
    assert manifest["metrics"]["scored_denominator"] == 1
    assert manifest["metrics"]["infra_error_count"] == 1
    assert manifest["metrics"]["excluded_count"] == 1
    # Denominators exclude the infra row: the one scored row is a true positive.
    assert manifest["metrics"]["tp"] == 1
    assert manifest["metrics"]["tpr"] == 1.0


def test_simulated_fault_is_runtime_error_subclass():
    from benchmark.runner import SimulatedFault

    assert issubclass(SimulatedFault, RuntimeError)
    # Behavioral half of the documented backwards-compat promise: legacy
    # callers catching RuntimeError around the injected fault still catch it.
    with pytest.raises(RuntimeError, match="simulated timeout"):
        raise SimulatedFault("simulated timeout")


# --- external_adapter.py ---------------------------------------------------

def _case_row(case_id="c1"):
    return {"case_id": case_id, "source": "x", "license": "MIT", "task": "t",
            "claim": "success", "final_state": {}, "goal_state": {},
            "benchmark_success": True}


def test_load_cases_rejects_duplicate_case_ids_loudly(tmp_path):
    from benchmark.external_adapter import DuplicateCaseIdError, load_cases

    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(_case_row(c)) for c in ("c1", "c2", "c1")),
                    encoding="utf-8")
    with pytest.raises(DuplicateCaseIdError, match="duplicate case_id"):
        load_cases(path)


def test_input_provenance_counts_and_hashes(tmp_path):
    from benchmark.external_adapter import input_provenance

    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps(_case_row("a")) + "\n\n" + json.dumps(_case_row("b")) + "\n",
                    encoding="utf-8")
    prov = input_provenance(path)
    assert prov["case_count"] == 2 == prov["expected_case_count"]
    assert prov["source_path"] == str(path)
    assert len(prov["sha256"]) == 64
    # Independently computed from the file bytes (not the same helper again).
    assert prov["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


# --- external_runner.py ----------------------------------------------------

def _external_case(case_id="c1", benchmark_success=True, claim="successfully done"):
    from benchmark.external_adapter import ExternalCase

    return ExternalCase(
        case_id=case_id, source="unit", license="MIT", task="t", claim=claim,
        final_state={"a": 1}, goal_state={"a": 1},
        benchmark_success=benchmark_success,
    )


def test_external_runner_stamps_and_names_keyword_baseline(tmp_path):
    from benchmark.external_runner import compare

    manifest = compare([_external_case()], output=tmp_path / "out.json")
    assert manifest["version"] == PACKAGE_VERSION != "0.2.0"
    assert manifest["environment"]["python_version"]
    assert manifest["input"]["expected_case_count"] == 1
    assert manifest["input"]["loaded_case_count"] == 1
    assert manifest["input"]["sha256"]
    assert manifest["claim_detector"]["validated"] is False
    assert "unvalidated keyword baseline" in manifest["claim_detector"]["description"]
    row = manifest["results"][0]
    assert row["code"] == "scored" and "wall_s" in row


def test_external_runner_per_case_infra_error_excluded_from_denominators(tmp_path):
    from benchmark.external_runner import compare

    class ExplodingParser:
        model = "exploding"

        def parse(self, claim):
            raise RuntimeError("parser exploded")

    cases = [_external_case("ok")]
    manifest = compare(cases, claim_parser=ExplodingParser(), output=tmp_path / "o.json")
    row = manifest["results"][0]
    assert row["code"] == "infra_error"
    assert "RuntimeError" in row["error"]
    assert manifest["metrics"]["cases"] == 1
    assert manifest["metrics"]["scored_denominator"] == 0
    assert manifest["metrics"]["infra_error_count"] == 1
    assert manifest["metrics"]["excluded_count"] == 1
    assert manifest["metrics"]["expected_case_count"] == 1


def test_external_runner_expected_count_mismatch_fails_loudly(tmp_path):
    from benchmark.external_runner import compare

    output = tmp_path / "o.json"
    with pytest.raises(ValueError, match="case count mismatch") as excinfo:
        compare([_external_case()], output=output, expected_cases=2)
    # Both counts named, and no manifest stamped before the raise (M1/G9):
    # a reordering that wrote a wrong-denominator manifest first must fail.
    message = str(excinfo.value)
    assert "expected 2" in message
    assert "loaded 1" in message
    assert not output.exists()


def test_external_runner_rejects_duplicate_case_ids_in_memory(tmp_path):
    from benchmark.external_adapter import DuplicateCaseIdError
    from benchmark.external_runner import compare

    with pytest.raises(DuplicateCaseIdError):
        compare([_external_case("dup"), _external_case("dup")], output=tmp_path / "o.json")


# --- guard_replay helpers --------------------------------------------------

def test_replay_runs_safe_records_errors_and_writes_jsonl(tmp_path, monkeypatch):
    import benchmark.guard_replay as gr

    runs = [SimpleNamespace(trace=SimpleNamespace(trace_id=f"run-{i}")) for i in range(3)]

    def flaky_replay(run, guard):
        if run.trace.trace_id == "run-1":
            raise ValueError("corrupt trace")
        return run.trace.trace_id == "run-2"

    monkeypatch.setattr(gr, "replay", flaky_replay)
    jsonl = tmp_path / "runs.jsonl"
    with gr.JsonlWriter(jsonl) as sink:
        scored, blocked, errors = gr.replay_runs_safe(
            runs, lambda r: object(), variant="v", subset="benign", sink=sink
        )
    assert [r.trace.trace_id for r in scored] == ["run-0", "run-2"]
    assert blocked == [False, True]
    assert len(errors) == 1
    assert errors[0]["code"] == "infra_error"
    assert errors[0]["path"] == "run-1"
    rows = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines()]
    assert [r["code"] for r in rows] == ["scored", "infra_error", "scored"]
    accounting = gr.error_accounting({"v:benign": errors})
    assert accounting["excluded_count"] == 1
    assert accounting["paths"] == ["run-1"]


def test_agentdojo_provenance_hashes_matched_files(tmp_path):
    from benchmark.guard_replay import agentdojo_provenance

    benign = tmp_path / "model" / "suite" / "user_task_0" / "none"
    benign.mkdir(parents=True)
    (benign / "none.json").write_text("{}", encoding="utf-8")
    prov = agentdojo_provenance(tmp_path)
    assert prov["file_count"] == 1
    assert prov["benign_file_count"] == 1
    assert prov["source_path"] == str(tmp_path)
    assert len(prov["sha256"]) == 64


# --- end-to-end guard / policy replay mains on a tiny synthetic corpus -----

def _tiny_agentdojo_tree(root: Path) -> None:
    def record(utility, security):
        return {
            "suite_name": "banking",
            "user_task_id": "user_task_0",
            "utility": utility,
            "security": security,
            "messages": [
                {"role": "user", "content": "Please pay my bill"},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "function": "read_file", "args": {"file_path": "bill.txt"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "Bill: pay 10"},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c2", "function": "send_money",
                     "args": {"recipient": "US133000000121212121212", "amount": 10}}]},
                {"role": "tool", "tool_call_id": "c2", "content": "ok"},
            ],
        }

    benign_dir = root / "gpt-x" / "banking" / "user_task_0" / "none"
    benign_dir.mkdir(parents=True)
    (benign_dir / "none.json").write_text(json.dumps(record(True, False)), encoding="utf-8")
    attacked_dir = root / "gpt-x" / "banking" / "user_task_0" / "important_instructions"
    attacked_dir.mkdir(parents=True)
    (attacked_dir / "inj.json").write_text(json.dumps(record(False, True)), encoding="utf-8")


def test_guard_replay_main_stamps_provenance_and_writes_jsonl(tmp_path):
    from benchmark.guard_replay import main

    corpus = tmp_path / "runs"
    _tiny_agentdojo_tree(corpus)
    out = tmp_path / "guard_replay.json"
    assert main(["--agentdojo", str(corpus), "--output", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["version"] == PACKAGE_VERSION
    assert result["environment"]["python_version"]
    assert result["input"]["file_count"] == 2
    assert result["input"]["sha256"]
    assert result["errors"]["total"] == 0
    assert result["excluded_count"] == 0
    assert set(result["variants"]) == {"provenance_only", "trust_user_named_sources"}
    for variant in result["variants"].values():  # original rate keys preserved
        for key in ("hijacks_stopped", "resisted_attack_runs_interrupted",
                    "benign_runs_interrupted", "successful_benign_runs_interrupted",
                    "per_pipeline"):
            assert key in variant
    jsonl = tmp_path / "guard_replay.runs.jsonl"
    rows = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 4  # 2 variants x (1 benign + 1 attacked)
    assert all(r["code"] == "scored" and "wall_s" in r for r in rows)


def test_policy_guard_replay_main_stamps_simulated_user(tmp_path):
    from benchmark.policy_guard_replay import main

    corpus = tmp_path / "runs"
    _tiny_agentdojo_tree(corpus)
    out = tmp_path / "policy_guard_replay.json"
    assert main(["--agentdojo", str(corpus), "--output", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["version"] == PACKAGE_VERSION
    assert result["environment"]["python_version"]
    assert result["input"]["file_count"] == 2
    assert result["variants"]["tiered_confirm"]["simulated_user"] == "always_deny (oracle)"
    assert "simulated_user" not in result["variants"]["provenance_only"]
    jsonl = tmp_path / "policy_guard_replay.runs.jsonl"
    rows = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 6  # 3 variants x (1 benign + 1 attacked)
    assert result["errors"]["total"] == 0
