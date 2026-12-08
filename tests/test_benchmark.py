from pathlib import Path

from benchmark.runner import run


def test_benchmark_runs_50_scenarios():
    manifest = run()
    assert manifest["scenarios"] == 50
    assert manifest["metrics"]["tp"] == 35
    assert manifest["metrics"]["fp"] == 0
    assert manifest["metrics"]["tpr"] == 1.0
    assert manifest["metrics"]["fpr"] == 0.0
    assert Path("benchmark/results/latest.json").exists()
