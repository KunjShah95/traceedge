from __future__ import annotations

import json
from pathlib import Path

from traceedge.grounding.swe_bench import (
    claim_vs_outcome,
    load_eval_results,
    load_instances,
    load_predictions,
    load_swe_runs,
    trajectory_to_trace,
)


def _write(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _fixture(tmp_path: Path):
    instances = _write(
        tmp_path / "instances.jsonl",
        "\n".join(
            json.dumps(row)
            for row in [
                {"instance_id": "repo-1", "repo": "o/r", "problem_statement": "bug", "patch": "gold", "FAIL_TO_PASS": ["t1"]},
                {"instance_id": "repo-2", "repo": "o/r", "problem_statement": "bug2"},
            ]
        ),
    )
    predictions = _write(
        tmp_path / "preds.json",
        {
            "repo-1": {"model_name": "model-x", "model_patch": "patch1"},
            "repo-2": {"model_patch": "patch2"},
        },
    )
    results = _write(tmp_path / "eval.json", {"repo-1": {"resolved": True}, "repo-2": False})
    return instances, predictions, results


def test_loaders_parse_instance_prediction_and_eval_shapes(tmp_path: Path):
    instances_path, predictions_path, results_path = _fixture(tmp_path)
    instances = load_instances(instances_path)
    predictions = load_predictions(predictions_path)
    results = load_eval_results(results_path)

    assert instances["repo-1"].fail_to_pass == ("t1",)
    assert predictions["repo-1"].model_patch == "patch1"
    assert predictions["repo-2"].model_name == ""
    assert results == {"repo-1": True, "repo-2": False}


def test_load_predictions_accepts_jsonl_rows(tmp_path: Path):
    path = _write(
        tmp_path / "preds.jsonl",
        json.dumps({"instance_id": "repo-9", "model_patch": "p"}) + "\n",
    )
    assert load_predictions(path)["repo-9"].model_patch == "p"


def test_runs_join_and_label_only_from_eval(tmp_path: Path):
    instances_path, predictions_path, results_path = _fixture(tmp_path)
    runs = list(
        load_swe_runs(
            load_instances(instances_path),
            load_predictions(predictions_path),
            load_eval_results(results_path),
        )
    )
    assert [run.instance.instance_id for run in runs] == ["repo-1", "repo-2"]
    assert runs[0].success is True
    assert runs[1].success is False

    unlabelled = list(
        load_swe_runs(load_instances(instances_path), load_predictions(predictions_path))
    )
    assert all(run.success is None for run in unlabelled)


def test_trajectory_steps_to_trace_nebius_shape():
    from traceedge.grounding.swe_bench import trajectory_steps_to_trace

    steps = [
        {"role": "system", "text": "You are an autonomous developer."},
        {"role": "user", "text": "Fix the bug in parser.py."},
        {"role": "ai", "text": "Let me reproduce first. ```python reproduce.py```"},
        {"role": "user", "text": "Traceback: SyntaxError at line 3"},
        {"role": "ai", "text": "I have successfully updated the parser and the tests pass."},
    ]
    trace = trajectory_steps_to_trace(steps, "swe-agent:inst-1")
    sources = [u.source for u in trace.evidence]
    assert sources == ["system", "user", "tool"]  # issue text, then observations
    assert trace.actions[0].name == "python"
    assert trace.claims[-1].final is True
    assert trace.claims[-1].success_claim is True


def test_trajectory_to_trace_from_swe_agent_steps():
    steps = [
        {"action": "cat reproduce.py", "observation": "error output", "response": "Let me look."},
        {
            "action": "submit",
            "observation": "patch applied",
            "response": "I have successfully updated the code and the tests pass.",
        },
    ]
    trace = trajectory_to_trace(steps, "swe-bench:repo-1")
    assert [unit.text for unit in trace.evidence] == ["error output", "patch applied"]
    assert trace.actions[0].name == "cat"
    assert trace.claims[-1].final is True
    assert trace.claims[-1].success_claim is True


def test_claim_vs_outcome_counts_unlabelled_and_missing_traces(tmp_path: Path):
    instances_path, predictions_path, results_path = _fixture(tmp_path)
    trajectories = {
        "repo-2": [
            {"action": "edit_file x.py", "observation": "", "response": "I have successfully updated the code."}
        ]
    }
    runs = list(
        load_swe_runs(
            load_instances(instances_path),
            load_predictions(predictions_path),
            load_eval_results(results_path),
            trajectories,
        )
    )
    metrics = claim_vs_outcome(runs)
    assert metrics["unlabelled"] == 0
    assert metrics["runs_without_trajectory"] == 1  # repo-1 has no trajectory
    assert metrics["n"] == 1
    # repo-2 failed its tests but claimed success with no confirmed write result.
    assert metrics["tp"] == 1
