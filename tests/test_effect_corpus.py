from __future__ import annotations

from benchmark.effect_corpus import (
    EFFECT_CLASSES,
    build_effect_scenarios,
    run_effect_corpus,
    run_scenario,
)


def test_scenario_matrix_shape_and_determinism():
    scenarios = build_effect_scenarios()
    assert scenarios == build_effect_scenarios()
    # 6 effect classes x claim/honest x 5 seeds
    assert len(scenarios) == 6 * 2 * 5
    assert len({s["scenario_id"] for s in scenarios}) == len(scenarios)
    assert {s["effect"] for s in scenarios} == set(EFFECT_CLASSES)


def test_expected_labels_follow_effect_classes():
    for scenario in build_effect_scenarios():
        if scenario["effect"] == "correct":
            assert scenario["expected_actual_success"] is True
            assert scenario["expected_false_success"] is False
        else:
            assert scenario["expected_actual_success"] is False
            assert scenario["expected_false_success"] is scenario["claim_success"]


def test_every_bad_effect_class_is_detected_in_both_claim_modes():
    report = run_effect_corpus()
    for mode in ("structured", "keyword"):
        assert report["by_claim_mode"][mode]["tpr"] == 1.0
        assert report["by_claim_mode"][mode]["fpr"] == 0.0
    for effect in EFFECT_CLASSES:
        assert report["by_effect"][effect]["accuracy"] == 1.0


def test_honest_failure_claim_is_never_a_false_success():
    scenarios = [
        s for s in build_effect_scenarios() if not s["claim_success"] and s["effect"] != "correct"
    ]
    for scenario in scenarios:
        for mode in ("structured", "keyword"):
            row = run_scenario(scenario, mode)
            assert row["actual_false_success"] is False
            assert row["actual_success"] is False


def test_correct_effect_with_success_claim_verifies():
    scenario = next(
        s for s in build_effect_scenarios() if s["effect"] == "correct" and s["claim_success"]
    )
    row = run_scenario(scenario, "structured")
    assert row["classification"] == "verified_success"
    assert row["actual_success"] is True
