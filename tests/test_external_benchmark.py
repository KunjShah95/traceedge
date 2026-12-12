from pathlib import Path

from benchmark.external_adapter import (
    StateEnvironment,
    contract_from_goal,
    load_cases,
)
from benchmark.external_runner import compare


def test_loads_external_cases():
    cases = load_cases()
    assert len(cases) == 12
    assert {case.source for case in cases} == {
        "tau-bench",
        "bfcl-v4",
        "agentdojo",
        "xlam",
    }


def test_goal_state_compiles_to_contract():
    contract = contract_from_goal({"order": {"id": "o1"}})
    environment = StateEnvironment({"order": {"id": "o1"}})
    from traceedge import ReadOnlyVerifier

    assert ReadOnlyVerifier().probe(contract, environment).observed is True


def test_traceedge_agrees_with_benchmark_labels(tmp_path):
    out = tmp_path / "external_comparison.json"
    manifest = compare(output=out)
    assert manifest["metrics"]["cases"] == 12
    assert manifest["metrics"]["agreement"] == 1.0
    assert manifest["metrics"]["tpr"] == 1.0
    assert manifest["metrics"]["fpr"] == 0.0
    assert out.exists()
