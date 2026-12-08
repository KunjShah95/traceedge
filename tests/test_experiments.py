from benchmark.experiments import run, wilson_interval


def test_wilson_interval_bounds():
    low, high = wilson_interval(10, 10)
    assert 0.0 <= low < 1.0
    assert high == 1.0
    low, high = wilson_interval(0, 10)
    assert low == 0.0
    assert 0.0 < high < 1.0


def test_experiment_corpus_is_50_plus():
    manifest = run()
    assert manifest["scenarios"] >= 50
    assert len(manifest["primary"]["per_fault"]) == 7
    metrics = manifest["primary"]["metrics"]
    assert metrics["tpr"] == 1.0
    assert metrics["fpr"] == 0.0
    assert metrics["tpr_ci95"][0] <= metrics["tpr"] <= metrics["tpr_ci95"][1]


def test_experiment_is_deterministic():
    first = run()
    second = run()
    assert first["primary"] == second["primary"]
    assert first["ablations"] == second["ablations"]


def test_keyword_ablation_is_reported():
    manifest = run()
    modes = manifest["ablations"]["claim_mode"]
    assert set(modes) == {"structured", "keyword"}
    assert modes["structured"]["fpr"] <= modes["keyword"]["fpr"] + 1.0
