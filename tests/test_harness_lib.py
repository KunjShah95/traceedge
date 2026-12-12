"""Tests for benchmark.harness_lib primitives."""

import json
import os

import pytest

from benchmark.harness_lib import (
    Budget,
    BudgetExceeded,
    FailureCode,
    RunManifest,
    compute_task_set_hash,
    denominator_eligible,
    environment_fingerprint,
)


def _manifest(**overrides):
    kwargs = dict(
        harness_name="test-harness",
        harness_version="0.0.1",
        model="fake-model",
        provider="fake",
        fingerprint={"os": "TestOS", "git_commit": "abc123"},
        git_commit="abc123",
        started_at="2026-01-01T00:00:00+00:00",
    )
    kwargs.update(overrides)
    return RunManifest(**kwargs)


# -- FailureCode / denominator -------------------------------------------


def test_denominator_eligible_rules():
    # Code-level eligibility (tau2 convention, DESIGN.md section 4):
    # SCORED and graded BUDGET_EXCEEDED count; INFRA_ERROR never does.
    # Episode-level grading is checked by episode_counts_in_denominator.
    assert denominator_eligible(FailureCode.SCORED) is True
    assert denominator_eligible(FailureCode.BUDGET_EXCEEDED) is True
    assert denominator_eligible(FailureCode.INFRA_ERROR) is False
    # String forms (as stored in episode records / JSON).
    assert denominator_eligible("scored") is True
    assert denominator_eligible("budget_exceeded") is True
    assert denominator_eligible("INFRA_ERROR") is False
    with pytest.raises(ValueError):
        denominator_eligible("nope")


def test_episode_counts_in_denominator_graded_vs_stop_rows():
    from benchmark.harness_lib import episode_counts_in_denominator

    assert episode_counts_in_denominator({"code": "scored", "passed": True})
    assert episode_counts_in_denominator({"code": "scored", "passed": False})
    # Graded budget episode (reward verdict present) counts, tau2-style.
    assert episode_counts_in_denominator({"code": "budget_exceeded", "reward": 0.0})
    assert episode_counts_in_denominator({"code": "budget_exceeded", "passed": False})
    # Ungraded budget-stop row (no verdict) does not count.
    assert not episode_counts_in_denominator({"code": "budget_exceeded", "reward": None})
    assert not episode_counts_in_denominator({"code": "budget_exceeded"})
    assert not episode_counts_in_denominator({"code": "infra_error", "passed": True})


def test_failure_code_is_str_enum():
    assert isinstance(FailureCode.SCORED, str)
    assert FailureCode.SCORED.value == "scored"
    assert FailureCode.BUDGET_EXCEEDED.value == "budget_exceeded"
    assert FailureCode.INFRA_ERROR.value == "infra_error"


# -- Budget ----------------------------------------------------------------


def test_budget_within_limits():
    budget = Budget(max_steps=10, max_tokens=1000, max_wall_s=60.0, max_cost_usd=1.0)
    assert budget.check(steps=9, tokens=999, wall_s=59.9, cost_usd=0.99) is None
    assert budget.exceeded_field(steps=0) is None
    budget.check_or_raise(steps=1, tokens=1)  # must not raise


def test_budget_triggers_at_and_over_limits():
    budget = Budget(max_steps=10, max_tokens=1000, max_wall_s=60.0, max_cost_usd=1.0)
    assert budget.check(steps=10) is FailureCode.BUDGET_EXCEEDED
    assert budget.check(steps=11) is FailureCode.BUDGET_EXCEEDED
    assert budget.check(tokens=1000) is FailureCode.BUDGET_EXCEEDED
    assert budget.check(wall_s=60.0) is FailureCode.BUDGET_EXCEEDED
    assert budget.check(cost_usd=1.0) is FailureCode.BUDGET_EXCEEDED
    assert budget.check(cost_usd=2.5) is FailureCode.BUDGET_EXCEEDED


def test_budget_unbounded_never_triggers():
    budget = Budget()
    assert budget.check(steps=10**9, tokens=10**12, wall_s=1e9, cost_usd=1e9) is None
    assert Budget(max_steps=None).check(steps=10**9) is None


def test_budget_exceeded_carries_code_and_limit():
    budget = Budget(max_tokens=100)
    with pytest.raises(BudgetExceeded) as excinfo:
        budget.check_or_raise(tokens=150)
    err = excinfo.value
    assert err.code is FailureCode.BUDGET_EXCEEDED
    assert err.limit == "max_tokens"
    assert err.limit_value == 100
    assert err.actual == 150


def test_budget_negative_limit_rejected():
    with pytest.raises(ValueError):
        Budget(max_steps=-1)


# -- Fingerprint -----------------------------------------------------------


def test_fingerprint_stable_and_wall_clock_independent():
    a = environment_fingerprint()
    b = environment_fingerprint()
    assert a == b
    # No timestamps / host-specific fields.
    for key in a:
        assert "time" not in key.lower() and "date" not in key.lower()
    assert "hostname" not in a and "user" not in a
    # JSON-serializable as-is (tuple would not round-trip; must be lists/strs).
    assert json.loads(json.dumps(a)) == a


def test_fingerprint_contents():
    fp = environment_fingerprint()
    assert fp["os"]
    assert fp["python_version"]
    assert fp["platform"]
    assert isinstance(fp["packages"], dict)
    # pydantic is a hard dependency of the repo; absent ones (tau2) are omitted.
    assert "pydantic" in fp["packages"]
    assert "tau2" not in fp["packages"] or fp["packages"]["tau2"]
    json.dumps(fp)  # must not raise


def test_fingerprint_git_failure_tolerated(tmp_path):
    fp = environment_fingerprint(repo_root=tmp_path)  # not a git repo
    assert fp["git_commit"] is None


# -- Task set hash ---------------------------------------------------------


def test_task_set_hash_order_independent_and_sensitive():
    tasks = ["b", "a", "c"]
    h1 = compute_task_set_hash(tasks)
    assert h1 == compute_task_set_hash(list(reversed(tasks)))
    assert h1 != compute_task_set_hash(["a", "b"])  # removal changes it
    assert h1 != compute_task_set_hash(["a", "b", "c", "d"])  # addition
    assert h1 != compute_task_set_hash(["a", "b", "C"])  # content change
    assert len(h1) == 64


def test_task_set_hash_dict_tasks():
    tasks = [{"id": "t1", "prompt": "x"}, {"id": "t2", "prompt": "y"}]
    h = compute_task_set_hash(tasks)
    assert h == compute_task_set_hash(list(reversed(tasks)))
    edited = [{"id": "t1", "prompt": "CHANGED"}, {"id": "t2", "prompt": "y"}]
    assert h != compute_task_set_hash(edited)


# -- Manifest round-trip ---------------------------------------------------


def test_manifest_round_trip_json():
    manifest = _manifest(
        sampling={"temperature": 0.0, "top_p": 1.0},
        seeds={"global": 7},
        grader_versions={"exact_match": "2"},
        budgets=Budget(max_steps=10, max_cost_usd=0.5),
        task_set_hash=compute_task_set_hash(["t1", "t2"]),
    )
    manifest.record_episode(task_id="t1", trial=0, code=FailureCode.SCORED,
                            passed=True, cost_usd=0.01, tokens=10, latency_s=1.0, seed=7)
    text = manifest.to_json()
    restored = RunManifest.from_json(text)
    assert restored.to_dict() == json.loads(text)
    assert restored.harness_name == "test-harness"
    assert restored.budgets == Budget(max_steps=10, max_cost_usd=0.5)
    assert restored.episodes[0]["code"] == "scored"
    # Stable-sorted keys: re-dumping is idempotent.
    assert restored.to_json() == text


def test_manifest_create_hashes_tasks():
    manifest = RunManifest.create(
        harness_name="h", harness_version="1",
        tasks=["x", "y"], fingerprint={}, git_commit=None,
        started_at="2026-01-01T00:00:00+00:00",
    )
    assert manifest.task_set_hash == compute_task_set_hash(["x", "y"])


def test_manifest_defaults_fill_fingerprint_and_git():
    manifest = RunManifest(harness_name="h", harness_version="1")
    assert manifest.fingerprint and "python_version" in manifest.fingerprint
    assert manifest.started_at  # stamped


# -- Summary / denominator -------------------------------------------------


def test_summary_pass_rate_over_scored_only():
    manifest = _manifest()
    manifest.record_episode(task_id="a", passed=True, code=FailureCode.SCORED,
                            cost_usd=0.01, tokens=100, latency_s=1.0)
    manifest.record_episode(task_id="b", passed=False, code=FailureCode.SCORED,
                            cost_usd=0.02, tokens=200, latency_s=2.0)
    manifest.record_episode(task_id="c", passed=None, code=FailureCode.INFRA_ERROR,
                            cost_usd=0.0, tokens=0, latency_s=0.5)
    manifest.record_episode(task_id="d", passed=None, code=FailureCode.BUDGET_EXCEEDED,
                            cost_usd=0.03, tokens=50, latency_s=3.0)
    s = manifest.summary()
    assert s["scored_denominator"] == 2
    assert s["passed"] == 1
    assert s["pass_rate"] == pytest.approx(0.5)
    assert s["infra_error_count"] == 1
    assert s["budget_exceeded_count"] == 1
    assert s["excluded_count"] == 2
    assert s["total_cost_usd"] == pytest.approx(0.06)
    assert s["total_tokens"] == 350
    assert s["total_episodes"] == 4


def test_summary_empty_pass_rate_is_none():
    s = _manifest().summary()
    assert s["scored_denominator"] == 0
    assert s["pass_rate"] is None


# -- Incremental flush / crash safety --------------------------------------


def test_record_episode_flushes_incrementally(tmp_path):
    out = tmp_path / "run.json"
    manifest = _manifest(output_path=str(out))
    manifest.record_episode(task_id="a", passed=True)
    first = json.loads(out.read_text(encoding="utf-8"))
    assert len(first["episodes"]) == 1
    manifest.record_episode(task_id="b", passed=False)
    second = json.loads(out.read_text(encoding="utf-8"))
    assert [e["task_id"] for e in second["episodes"]] == ["a", "b"]
    # No temp files left behind on the success path.
    assert list(tmp_path.glob(".*.tmp*")) == []


def test_crash_mid_write_leaves_previous_file_intact(tmp_path, monkeypatch):
    out = tmp_path / "run.json"
    manifest = _manifest(output_path=str(out))
    manifest.record_episode(task_id="a", passed=True, cost_usd=0.01)
    good_bytes = out.read_bytes()
    assert len(json.loads(good_bytes)["episodes"]) == 1

    def dying_replace(src, dst):
        raise OSError("simulated crash during atomic rename")

    monkeypatch.setattr(os, "replace", dying_replace)
    with pytest.raises(OSError):
        manifest.record_episode(task_id="b", passed=True, cost_usd=0.02)

    # Previous file is byte-for-byte intact and still parses.
    assert out.read_bytes() == good_bytes
    assert len(json.loads(out.read_text(encoding="utf-8"))["episodes"]) == 1
    # Temp file cleaned up.
    assert list(tmp_path.glob(".*.tmp*")) == []


def test_truncated_temp_does_not_corrupt_destination(tmp_path):
    out = tmp_path / "run.json"
    manifest = _manifest(output_path=str(out))
    manifest.record_episode(task_id="a", passed=True)
    # Simulate a process killed mid-write: garbage left in the temp file,
    # destination never replaced.
    tmp = out.with_name(f".{out.name}.tmp99999")
    tmp.write_text('{"episodes": [{"task_id": "a"', encoding="utf-8")
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [e["task_id"] for e in data["episodes"]] == ["a"]
    # Next successful flush overwrites cleanly.
    manifest.record_episode(task_id="b", passed=False)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [e["task_id"] for e in data["episodes"]] == ["a", "b"]


# -- Smoke demo ------------------------------------------------------------


def test_smoke_demo_summary():
    from benchmark.harness_lib import run_smoke_demo

    s = run_smoke_demo()
    assert s["pass_rate"] == 0.5
    assert s["scored_denominator"] == 2
    assert s["infra_error_count"] == 1
