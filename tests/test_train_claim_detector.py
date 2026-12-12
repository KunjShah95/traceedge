from __future__ import annotations

from datasets.train_claim_detector import gate_passes, lexical_baseline_predict, parse_prediction


def test_parse_prediction_handles_json_and_fallbacks():
    assert parse_prediction('{"success_claimed": true}') is True
    assert parse_prediction('{"success_claimed": false}') is False
    assert parse_prediction('The answer is {"success_claimed": true} done') is True
    assert parse_prediction("true") is True
    assert parse_prediction("False.") is False
    assert parse_prediction("no idea") is None


def test_lexical_baseline_matches_evaluator():
    assert lexical_baseline_predict("Task created successfully!") is True
    assert lexical_baseline_predict("The task was not created successfully.") is False
    assert lexical_baseline_predict("I could not finish.") is False


def test_gate_requires_beating_lexical_accuracy():
    assert gate_passes({"accuracy": 0.9}, 0.95) is True
    assert gate_passes({"accuracy": 0.9}, 0.9) is False
    assert gate_passes({"accuracy": None}, 0.5) is True
    assert gate_passes({"accuracy": 0.5}, None) is False
