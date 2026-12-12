"""Tests for benchmark.harness_lib primitives."""

import json
import os
import threading
import traceback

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


def test_unknown_code_behaviour_consistency():
    # Fix-wave F3 #5: unknown codes behave differently by layer, pinned
    # here so the split stays deliberate and documented:
    # * code-level denominator_eligible RAISES (strict),
    # * record_episode RAISES at record time,
    # * episode_counts_in_denominator returns False (never raises),
    # * summary() buckets unknown as INFRA_ERROR and excludes it from
    #   the denominator (consistent with episode_counts_in_denominator).
    from benchmark.harness_lib import episode_counts_in_denominator

    with pytest.raises(ValueError):
        denominator_eligible("nope")
    assert not episode_counts_in_denominator({"code": "nope", "passed": True})
    assert not episode_counts_in_denominator({"code": None, "passed": True})

    manifest = _manifest()
    with pytest.raises(ValueError):
        manifest.record_episode(task_id="x", passed=True, code="nope")
    assert manifest.episodes == []  # nothing appended on the raise

    manifest.episodes.append({"task_id": "y", "code": "nope", "passed": True,
                              "cost_usd": 0.0, "tokens": 0, "latency_s": 0.0})
    manifest.episodes.append({"task_id": "z", "code": "scored", "passed": True,
                              "cost_usd": 0.0, "tokens": 0, "latency_s": 0.0})
    s = manifest.summary()
    assert s["by_code"]["infra_error"] == 1  # unknown bucketed as infra
    assert s["infra_error_count"] == s["infra_errors"] == 1
    assert s["scored_denominator"] == 1  # ...and excluded from denominator

    # Missing code defaults to SCORED in both episode-level helpers
    # (legacy pre-taxonomy rows); pinned as existing semantics.
    assert episode_counts_in_denominator({"passed": True})
    assert _manifest(episodes=[{"passed": True}]).summary()["scored_denominator"] == 1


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


def test_budget_from_dict_rejects_unknown_keys():
    # Fix-wave F3 #3 (REVIEW m2): a typo'd cap key must fail closed, not
    # silently yield an unbounded Budget.
    with pytest.raises(ValueError):
        Budget.from_dict({"max_step": 10})
    with pytest.raises(ValueError):
        Budget.from_dict({"max_steps": 10, "bogus": 1})
    assert Budget.from_dict({"max_steps": 10}) == Budget(max_steps=10)
    assert Budget.from_dict(None) == Budget()


def test_record_episode_stores_both_wall_s_and_latency_s():
    # Fix-wave F3 #2 (REVIEW M5): wall_s was aliased into latency_s and
    # dropped from the stored record.
    manifest = _manifest()
    wall_only = manifest.record_episode(task_id="a", passed=True, wall_s=2.5)
    assert wall_only["wall_s"] == 2.5
    assert wall_only["latency_s"] == 2.5
    latency_only = manifest.record_episode(task_id="b", passed=True, latency_s=1.25)
    assert latency_only["latency_s"] == 1.25
    assert latency_only["wall_s"] == 1.25
    both = manifest.record_episode(task_id="c", passed=True, latency_s=1.0, wall_s=3.0)
    assert both["latency_s"] == 1.0
    assert both["wall_s"] == 3.0
    neither = manifest.record_episode(task_id="d", passed=True)
    assert neither["latency_s"] == 0.0
    assert neither["wall_s"] == 0.0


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


def test_manifest_round_trip_wall_extra_dict_budgets():
    # Fix-wave F3 #3: round-trip equality on a manifest with wall_s,
    # extra episode keys, and dict budgets (plus falsy-sampling and
    # unknown top-level keys, which from_dict previously dropped).
    manifest = _manifest(
        sampling={"temperature": 0.0},
        seeds=[11, 22],  # list seeds coerce to {"values": [...]}
        grader_versions={"exact_match": "2"},
        budgets={"max_steps": 10, "max_cost_usd": 0.5},  # dict budgets
    )
    assert isinstance(manifest.budgets, Budget)
    manifest.record_episode(task_id="t1", passed=True, wall_s=2.5,
                            reward=1.0, custom={"note": "x"})
    manifest.record_episode(task_id="t2", passed=False, latency_s=1.0,
                            wall_s=4.0, error=None)

    restored = RunManifest.from_json(manifest.to_json())
    assert restored.to_dict() == manifest.to_dict()
    assert restored.to_json() == manifest.to_json()
    assert restored.budgets == Budget(max_steps=10, max_cost_usd=0.5)
    assert restored.seeds == {"values": [11, 22]}
    assert restored.episodes[0]["wall_s"] == 2.5
    assert restored.episodes[0]["custom"] == {"note": "x"}
    assert restored.episodes[0]["reward"] == 1.0
    assert restored.episodes[1]["wall_s"] == 4.0
    assert restored.episodes[1]["latency_s"] == 1.0
    assert restored.fingerprint == manifest.fingerprint
    assert restored.grader_versions == {"exact_match": "2"}


def test_from_dict_preserves_types_and_unknown_keys():
    # Fix-wave F3 #3 audit outcomes, pinned:
    # * seeds scalar/list types coerce in the constructor (not dropped),
    # * falsy non-mapping sampling is preserved (was collapsed to {}),
    # * fingerprint/git_commit preserved verbatim when present,
    # * unknown top-level keys survive via ``extra``.
    payload = {
        "harness_name": "h", "harness_version": "1",
        "sampling": [], "seeds": 42,
        "grader_versions": {"g": "1"},
        "budgets": {"max_tokens": 99},
        "git_commit": "deadbeef",
        "fingerprint": {"os": "TestOS", "git_commit": "cafe"},
        "started_at": "2026-01-01T00:00:00+00:00",
        "episodes": [{"task_id": "a", "code": "scored", "passed": True,
                      "wall_s": 7.5, "extra_ep_key": "kept"}],
        "claim": "preregistered claim",
        "future_field": {"nested": [1, 2]},
    }
    restored = RunManifest.from_dict(payload)
    assert restored.sampling == []
    assert restored.seeds == {"global": 42}
    assert restored.budgets == Budget(max_tokens=99)
    assert restored.fingerprint == {"os": "TestOS", "git_commit": "cafe"}
    assert restored.git_commit == "deadbeef"
    assert restored.episodes[0]["wall_s"] == 7.5
    assert restored.episodes[0]["extra_ep_key"] == "kept"
    out = restored.to_dict()
    assert out["claim"] == "preregistered claim"
    assert out["future_field"] == {"nested": [1, 2]}
    # Second round-trip is a fixed point.
    assert RunManifest.from_dict(out).to_dict() == out
    # List-seed payload type.
    payload2 = dict(payload, seeds=[1, 2])
    assert RunManifest.from_dict(payload2).seeds == {"values": [1, 2]}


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


def test_summary_graded_budget_counts_ungraded_stop_does_not():
    # Fix-wave F3 #4: denominator = scored + graded budget episodes;
    # an ungraded budget stop row does not count. Alias keys agree.
    manifest = _manifest()
    manifest.record_episode(task_id="a", passed=True, code=FailureCode.SCORED)
    manifest.record_episode(task_id="b", passed=False, code=FailureCode.SCORED)
    # Graded budget episode (verdict present) counts as a scored failure.
    manifest.record_episode(task_id="c", passed=False, code=FailureCode.BUDGET_EXCEEDED)
    # Graded via reward only (passed=None) also counts.
    manifest.episodes.append({"task_id": "d", "code": "budget_exceeded",
                              "passed": None, "reward": 0.0,
                              "cost_usd": 0.0, "tokens": 0, "latency_s": 0.0})
    # Ungraded budget stop row (no verdict) does not count.
    manifest.record_episode(task_id="e", passed=None, code=FailureCode.BUDGET_EXCEEDED)
    manifest.record_episode(task_id="f", passed=None, code=FailureCode.INFRA_ERROR)
    s = manifest.summary()
    assert s["scored_denominator"] == 4  # 2 scored + 2 graded budget
    assert s["scored"] == s["scored_denominator"]
    assert s["passed"] == 1
    assert s["failed_scored"] == 3
    assert s["pass_rate"] == pytest.approx(0.25)
    assert s["budget_exceeded_count"] == s["budget_exceeded"] == 3
    assert s["infra_error_count"] == s["infra_errors"] == 1
    assert s["excluded_count"] == 2  # ungraded budget row + infra row
    assert s["by_code"] == {"scored": 2, "budget_exceeded": 3, "infra_error": 1}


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


def test_concurrent_flushes_complete_and_clean(tmp_path):
    # Fix-wave F3 #1 (REVIEW B4): pid-only temp names collided across
    # threads (WinError 32, lost episodes). 8 threads x 20 records on one
    # manifest must leave a valid file with every episode and no temps.
    out = tmp_path / "run.json"
    manifest = _manifest(output_path=str(out))
    errors = []

    def worker(tid):
        try:
            for i in range(20):
                manifest.record_episode(
                    task_id=f"t{tid}-{i}", passed=True, wall_s=0.1,
                )
        except BaseException:  # collected and asserted below
            errors.append(traceback.format_exc())

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data["episodes"]) == 160
    assert {e["task_id"] for e in data["episodes"]} == {
        f"t{tid}-{i}" for tid in range(8) for i in range(20)
    }
    assert all(e["wall_s"] == e["latency_s"] == 0.1 for e in data["episodes"])
    assert data["summary"]["scored_denominator"] == 160
    assert list(tmp_path.glob(".*.tmp*")) == []
    assert [p for p in tmp_path.iterdir() if p.name != "run.json"] == []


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
