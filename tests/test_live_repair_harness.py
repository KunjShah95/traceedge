"""Wave-2 tests for benchmark/live_repair harness hardening.

Offline only: no tau2 checkout required, no API calls. The tau2-facing
paths are exercised via injected stubs (orchestrator_factory /
snapshots_fn / score_fn) and fake tau2 evaluator modules.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import types
from types import SimpleNamespace

import pytest

from benchmark.harness_lib import Budget, FailureCode, denominator_eligible
from benchmark.live_repair.harness import (
    atomic_write_json,
    build_llm_args,
    classify_endpoint,
    code_for_termination,
    compute_config_hash,
    derived_seed,
    endpoint_info,
    episode_resume_key,
    extract_served_metadata,
    is_episode_done,
    partition_resume,
    provider_pin_attempt_info,
    provider_pin_for_model,
    sampling_hash,
    verify_provider_pin,
)
from benchmark.live_repair.repair_runner import _score, run_episode, run_noop_control
from benchmark.live_repair.run_pilot import PilotManifest, select_tasks, summarize


def _cfg(model="openrouter/openai/gpt-4o-mini", base_seed=12345, task_set_hash="tsh-1",
         pin=True):
    s = sampling_hash(build_llm_args(model, pin_provider=pin),
                      build_llm_args(model, pin_provider=pin))
    return compute_config_hash(model=model, base_seed=base_seed,
                               sampling_hash_value=s, task_set_hash=task_set_hash), s


# -- derived seeds ---------------------------------------------------------

def test_derived_seed_matches_spec_formula_and_is_deterministic():
    expected = (12345 + int(hashlib.sha256(b"7|control|0").hexdigest()[:8], 16)) % (2**31)
    assert derived_seed(12345, "7", "control", 0) == expected
    assert derived_seed(12345, "7", "control", 0) == derived_seed(12345, "7", "control", 0)
    assert derived_seed(12345, "7", "control") == expected  # trial defaults to 0
    # Always inside signed-32-bit-safe seed range.
    for task in ("7", "8", "99", "123"):
        for arm in ("control", "repair"):
            assert 0 <= derived_seed(12345, task, arm, 0) < 2**31


def test_derived_seed_distinct_across_task_arm_trial():
    seeds = {
        derived_seed(1, "7", "control", 0),
        derived_seed(1, "8", "control", 0),
        derived_seed(1, "7", "repair", 0),
        derived_seed(1, "7", "control", 1),
        derived_seed(2, "7", "control", 0),
    }
    assert len(seeds) == 5


# -- provider pinning / endpoint -------------------------------------------

def test_provider_pin_for_gpt4o_mini_openrouter():
    pin = provider_pin_for_model("openrouter/openai/gpt-4o-mini")
    assert pin == {"order": ["openai"], "only": ["openai"], "allow_fallbacks": False}
    args = build_llm_args("openrouter/openai/gpt-4o-mini")
    assert args["temperature"] == 0.0
    assert args["extra_body"]["provider"]["only"] == ["openai"]


def test_provider_pin_absent_for_direct_and_when_disabled():
    # Direct OpenAI has no OpenRouter routing to pin.
    assert provider_pin_for_model("openai/gpt-4o-mini") is None
    assert provider_pin_for_model("gpt-4o-mini") is None
    assert "extra_body" not in build_llm_args("openai/gpt-4o-mini")
    assert "extra_body" not in build_llm_args("openrouter/openai/gpt-4o-mini",
                                              pin_provider=False)
    # ...but the skip is stamped explicitly, never silently dropped.
    direct = build_llm_args("openai/gpt-4o-mini")
    assert direct["provider_pin"] is None
    assert "not an openrouter model" in direct["pin_skipped_reason"]
    disabled = build_llm_args("openrouter/openai/gpt-4o-mini", pin_provider=False)
    assert disabled["provider_pin"] is None
    assert "disabled" in disabled["pin_skipped_reason"]
    # Pin on/off now changes the sampling hash even for direct models.
    assert sampling_hash(direct, direct) != sampling_hash(
        build_llm_args("openai/gpt-4o-mini", pin_provider=False),
        build_llm_args("openai/gpt-4o-mini", pin_provider=False))


def test_provider_pin_empty_vendor_stamped_not_dropped():
    # openrouter/<model> has no vendor segment to pin: pin is None and the
    # reason is stamped in llm_args / endpoint info instead of an empty pin.
    assert provider_pin_for_model("openrouter/gpt-4o-mini") is None
    assert provider_pin_for_model("openrouter//gpt-4o-mini") is None
    args = build_llm_args("openrouter/gpt-4o-mini")
    assert args["provider_pin"] is None
    assert "vendor segment" in args["pin_skipped_reason"]
    assert "extra_body" not in args
    info = provider_pin_attempt_info("openrouter/gpt-4o-mini")
    assert info["provider_pin"] is None and info["pin_attempted"] is False
    assert "vendor segment" in info["pin_skipped_reason"]
    assert endpoint_info("openrouter/gpt-4o-mini", "openrouter/gpt-4o-mini")[
        "pin_skipped_reason"]


def test_provider_pin_vendor_known_and_case_insensitive():
    assert provider_pin_for_model("openrouter/google/gemini-2.5-flash")["only"] == ["google"]
    assert provider_pin_for_model("openrouter/anthropic/claude-3-5-sonnet")["only"] == ["anthropic"]
    # Case variants classify + pin identically (no silent escape by casing).
    assert provider_pin_for_model("OpenRouter/openai/gpt-4o-mini")["only"] == ["openai"]
    assert provider_pin_for_model("OPENROUTER/OPENAI/GPT-4O-MINI")["only"] == ["openai"]
    assert classify_endpoint("OpenRouter/openai/gpt-4o-mini") == "openrouter"
    args = build_llm_args("OpenRouter/openai/gpt-4o-mini")
    assert args["extra_body"]["provider"]["only"] == ["openai"]
    assert args["pin_skipped_reason"] is None


def test_verify_provider_pin_matrix():
    pin = {"order": ["openai"], "only": ["openai"], "allow_fallbacks": False}
    match = verify_provider_pin(pin=pin, served_providers=["openai"],
                                  served_models=["openai/gpt-4o-mini"],
                                  requested_model="openrouter/openai/gpt-4o-mini")
    assert match["pin_verified"] is True and match["pin_mismatch"] is False
    # Vendor derived from the served model alone also verifies.
    by_model = verify_provider_pin(pin=pin, served_providers=[],
                                   served_models=["openai/gpt-4o-mini"],
                                   requested_model="openrouter/openai/gpt-4o-mini")
    assert by_model["pin_verified"] is True
    # Provider substitution: mismatch flagged, verified False.
    bad_provider = verify_provider_pin(pin=pin, served_providers=["anthropic"],
                                       served_models=["openai/gpt-4o-mini"],
                                       requested_model="openrouter/openai/gpt-4o-mini")
    assert bad_provider["pin_verified"] is False and bad_provider["pin_mismatch"] is True
    assert "anthropic" in bad_provider["pin_mismatch_detail"]
    # Model substitution (right provider, wrong model): mismatch.
    bad_model = verify_provider_pin(pin=pin, served_providers=["openai"],
                                    served_models=["openai/gpt-4o"],
                                    requested_model="openrouter/openai/gpt-4o-mini")
    assert bad_model["pin_mismatch"] is True and bad_model["pin_verified"] is False
    # No served metadata: unknown, not verified, not a mismatch.
    unknown = verify_provider_pin(pin=pin, served_providers=[], served_models=[],
                                  requested_model="openrouter/openai/gpt-4o-mini")
    assert unknown["pin_verified"] is None and unknown["pin_mismatch"] is False
    # No pin requested: unverifiable (None), never a mismatch.
    no_pin = verify_provider_pin(pin=None, served_providers=["openai"],
                                 served_models=["openai/gpt-4o-mini"],
                                 requested_model="openai/gpt-4o-mini")
    assert no_pin["pin_verified"] is None and no_pin["pin_mismatch"] is False


def test_endpoint_class_and_openrouter_fallback_stamp():
    assert classify_endpoint("openrouter/openai/gpt-4o-mini") == "openrouter"
    assert classify_endpoint("openai/gpt-4o-mini") == "openai_direct"
    info = endpoint_info("openrouter/openai/gpt-4o-mini", "openai/gpt-4o-mini")
    assert info["endpoint_class"] == "openai_direct"
    assert info["fallback_from_openrouter"] is True
    info2 = endpoint_info("openrouter/openai/gpt-4o-mini",
                          "openrouter/openai/gpt-4o-mini")
    assert info2["endpoint_class"] == "openrouter"
    assert info2["fallback_from_openrouter"] is False
    assert info2["provider_pin"]["only"] == ["openai"]


def test_sampling_and_config_hash_sensitivity():
    a = build_llm_args("openrouter/openai/gpt-4o-mini")
    b = build_llm_args("openrouter/openai/gpt-4o-mini", pin_provider=False)
    assert sampling_hash(a, a) != sampling_hash(b, b)
    cfg, s = _cfg()
    other_seed = compute_config_hash(
        model="openrouter/openai/gpt-4o-mini", base_seed=999,
        sampling_hash_value=s, task_set_hash="tsh-1")
    other_model = compute_config_hash(
        model="openai/gpt-4o-mini", base_seed=12345,
        sampling_hash_value=s, task_set_hash="tsh-1")
    other_tasks = compute_config_hash(
        model="openrouter/openai/gpt-4o-mini", base_seed=12345,
        sampling_hash_value=s, task_set_hash="tsh-2")
    assert len({cfg, other_seed, other_model, other_tasks}) == 4


def test_extract_served_metadata_from_raw_data_and_attrs():
    msgs = [
        SimpleNamespace(model=None, raw_data={
            "model": "openai/gpt-4o-mini",
            "_hidden_params": {"provider": "openai"}}),
        SimpleNamespace(served_model="openai/gpt-4o-mini", served_provider="openai",
                        raw_data={}),
        SimpleNamespace(raw_data={}),
    ]
    out = extract_served_metadata(msgs)
    assert out == {"served_models": ["openai/gpt-4o-mini"],
                   "served_providers": ["openai"]}
    assert extract_served_metadata(None) == {"served_models": [], "served_providers": []}


# -- termination -> code mapping --------------------------------------------

def test_code_for_termination_mapping():
    assert code_for_termination("max_steps") is FailureCode.BUDGET_EXCEEDED
    assert code_for_termination("timeout") is FailureCode.BUDGET_EXCEEDED
    assert code_for_termination("context_window_exceeded") is FailureCode.BUDGET_EXCEEDED
    assert code_for_termination("infrastructure_error") is FailureCode.INFRA_ERROR
    assert code_for_termination("unexpected_error") is FailureCode.INFRA_ERROR
    assert code_for_termination("agent_stop") is FailureCode.SCORED
    assert code_for_termination("user_stop") is FailureCode.SCORED
    assert code_for_termination(None) is FailureCode.SCORED


# -- resume identity ---------------------------------------------------------

def _ep(task_id="7", arm="control", code="scored", error=None, cfg=None):
    ep = {"task_id": task_id, "arm": arm, "code": code, "error": error,
          "reward": 1.0}
    if cfg is not None:
        ep["config_hash"] = cfg
    return ep


def test_is_episode_done_requires_matching_config_scored_no_error():
    cfg, _ = _cfg()
    assert is_episode_done(_ep(cfg=cfg), cfg)
    assert not is_episode_done(_ep(cfg="different"), cfg)
    assert not is_episode_done(_ep(cfg=None), cfg)          # legacy: no hash
    assert not is_episode_done(_ep(cfg=cfg, error="boom"), cfg)
    assert not is_episode_done(_ep(cfg=cfg, code="infra_error"), cfg)
    # Graded budget episode (reward present via _ep) is done; an ungraded
    # budget-stop row (reward None) stays retriable.
    assert is_episode_done(_ep(cfg=cfg, code="budget_exceeded"), cfg)
    _stop = _ep(cfg=cfg, code="budget_exceeded")
    _stop["reward"] = None
    assert not is_episode_done(_stop, cfg)


def test_partition_resume_mismatch_and_retriable():
    cfg, _ = _cfg()
    episodes = [
        _ep("1", "control", cfg=cfg),                       # done
        _ep("2", "control", cfg="old-config"),              # mismatch (model/seed changed)
        _ep("3", "control", cfg=cfg, error="provider down"),  # retriable
        _ep("4", "repair", code="infra_error", cfg=cfg),    # retriable
        _ep("5", "control", cfg=None),                      # legacy -> mismatch
        _ep("6", "control", code="budget_exceeded", cfg=cfg),  # retriable
    ]
    kept, done, mismatch, retriable = partition_resume(episodes, cfg)
    # Task 6 is a graded budget episode (reward present) -> done/kept;
    # ungraded budget-stop rows are the retriable budget case.
    assert [e["task_id"] for e in kept] == ["1", "6"]
    # Done keys are per-episode (task_id, arm, trial, derived_seed).
    assert done == {("1", "control", 0, None), ("6", "control", 0, None)}
    assert [e["task_id"] for e in mismatch] == ["2", "5"]
    assert [e["task_id"] for e in retriable] == ["3", "4"]
    _stop = _ep("7", "control", code="budget_exceeded", cfg=cfg)
    _stop["reward"] = None
    _, _, _, retriable2 = partition_resume([_stop], cfg)
    assert [e["task_id"] for e in retriable2] == ["7"]


def test_partition_resume_trial_dimension_and_dedupe_last_wins():
    cfg, _ = _cfg()
    def ep(trial, reward):
        return {"task_id": "1", "arm": "control", "trial": trial,
                "derived_seed": derived_seed(12345, "1", "control", trial),
                "seed": derived_seed(12345, "1", "control", trial),
                "base_seed": 12345, "code": "scored", "error": None,
                "reward": reward, "config_hash": cfg}
    trial0_first, trial1, trial0_last = ep(0, 1.0), ep(1, 0.0), ep(0, 0.5)
    kept, done, mismatch, retriable = partition_resume(
        [trial0_first, trial1, trial0_last], cfg, base_seed=12345)
    # Trial 0 and trial 1 are distinct done keys; the duplicate trial-0 row
    # is dropped (superseded, last wins) instead of double-counting.
    assert done == {episode_resume_key(trial0_last), episode_resume_key(trial1)}
    assert [e["reward"] for e in kept] == [0.5, 0.0]
    assert mismatch == [trial0_first] and retriable == []
    assert is_episode_done(trial1, cfg, base_seed=12345)
    assert episode_resume_key(trial1) != episode_resume_key(trial0_last)


def test_partition_resume_seed_identity_verified_against_derivation():
    cfg, _ = _cfg()
    good = {"task_id": "7", "arm": "control", "trial": 0,
            "derived_seed": derived_seed(12345, "7", "control", 0),
            "base_seed": 12345, "code": "scored", "error": None,
            "reward": 1.0, "config_hash": cfg}
    wrong_seed = dict(good, derived_seed=999999)
    wrong_base = dict(good, base_seed=777)
    no_seed = {k: v for k, v in good.items() if k not in ("derived_seed", "seed")}
    kept, done, mismatch, retriable = partition_resume(
        [good, wrong_seed, wrong_base, no_seed], cfg, base_seed=12345)
    assert kept == [good] and done == {episode_resume_key(good)}
    assert mismatch == [wrong_seed, wrong_base, no_seed] and retriable == []
    # Without a base seed (legacy callers) verification is skipped.
    kept2, _, _, _ = partition_resume([wrong_seed], cfg)
    assert kept2 == [wrong_seed]


def test_config_hash_extra_covers_budgets_timeout_repair_and_tau2():
    cfg, s = _cfg()
    base = compute_config_hash(model="openrouter/openai/gpt-4o-mini", base_seed=12345,
                               sampling_hash_value=s, task_set_hash="tsh-1")
    with_extra = compute_config_hash(
        model="openrouter/openai/gpt-4o-mini", base_seed=12345,
        sampling_hash_value=s, task_set_hash="tsh-1",
        extra={"budgets": {"max_cost_usd": 8.0}, "max_repair_steps": 8,
               "episode_timeout_s": 900.0, "tau2_git_commit": "abc"})
    changed_budget = compute_config_hash(
        model="openrouter/openai/gpt-4o-mini", base_seed=12345,
        sampling_hash_value=s, task_set_hash="tsh-1",
        extra={"budgets": {"max_cost_usd": 4.0}, "max_repair_steps": 8,
               "episode_timeout_s": 900.0, "tau2_git_commit": "abc"})
    changed_tau2 = compute_config_hash(
        model="openrouter/openai/gpt-4o-mini", base_seed=12345,
        sampling_hash_value=s, task_set_hash="tsh-1",
        extra={"budgets": {"max_cost_usd": 8.0}, "max_repair_steps": 8,
               "episode_timeout_s": 900.0, "tau2_git_commit": "def"})
    assert len({base, with_extra, changed_budget, changed_tau2}) == 4


# -- infra classification: stubbed failing orchestrator ----------------------

class _FakeDB:
    def __init__(self, data):
        self._data = data

    def model_dump(self):
        return dict(self._data)


def _fake_env(data):
    return SimpleNamespace(
        tools=SimpleNamespace(db=_FakeDB(data)),
        get_response=lambda tc: SimpleNamespace())


def test_run_episode_phase1_failure_is_infra_error_record():
    task = SimpleNamespace(id="7")

    class FailingOrchestrator:
        environment = _fake_env({"x": 1})

        def run(self):
            raise RuntimeError("provider 503")

    def factory(task_, seed_, agent_args, user_args):
        assert agent_args["extra_body"]["provider"]["only"] == ["openai"]
        return FailingOrchestrator()

    rec = run_episode(
        task, "control", "openrouter/openai/gpt-4o-mini",
        base_seed=12345, orchestrator_factory=factory,
        snapshots_fn=lambda t: ({"x": 1}, {"x": 2}),
        score_fn=lambda sim, t: {"reward": 1.0, "db_match": True, "error": None})
    assert rec["code"] == "infra_error"
    assert denominator_eligible(rec["code"]) is False
    assert rec["oracle"] == "gold-derived"
    assert rec["error"].startswith("phase1: RuntimeError")
    assert rec["reward"] is None and rec["cost_usd"] == 0.0
    assert rec["base_seed"] == 12345
    assert rec["derived_seed"] == derived_seed(12345, "7", "control", 0)
    assert rec["seed"] == rec["derived_seed"]
    assert rec["config_hash"]
    assert rec["llm_args_agent"]["extra_body"]["provider"]["only"] == ["openai"]
    assert rec["llm_args_user"] == rec["llm_args_agent"]


def test_run_episode_stubbed_success_is_scored_with_identity():
    task = SimpleNamespace(id="9")
    sim = SimpleNamespace(messages=[], termination_reason="agent_stop",
                          agent_cost=0.01, user_cost=0.01)
    orch = SimpleNamespace(environment=_fake_env({"x": 2}), run=lambda: sim)
    rec = run_episode(
        task, "control", "openrouter/openai/gpt-4o-mini", 777,
        orchestrator_factory=lambda *a: orch,
        snapshots_fn=lambda t: ({"x": 1}, {"x": 2}),
        score_fn=lambda s, t: {"reward": 1.0, "db_match": True, "error": None,
                               "grader_fallback": False, "code": "scored"})
    assert rec["code"] == "scored"
    assert rec["base_seed"] == 777  # legacy positional seed treated as base
    assert rec["derived_seed"] == derived_seed(777, "9", "control", 0)
    assert rec["contract_before"]["satisfied"] is True
    assert rec["budget"]["max_wall_s"] == 900.0


def _stub_episode_with_messages(messages, model="openrouter/openai/gpt-4o-mini"):
    task = SimpleNamespace(id="9")
    sim = SimpleNamespace(messages=messages, termination_reason="agent_stop",
                          agent_cost=0.01, user_cost=0.01)
    orch = SimpleNamespace(environment=_fake_env({"x": 2}), run=lambda: sim)
    return run_episode(
        task, "control", model, 777,
        orchestrator_factory=lambda *a: orch,
        snapshots_fn=lambda t: ({"x": 1}, {"x": 2}),
        score_fn=lambda s, t: {"reward": 1.0, "db_match": True, "error": None,
                               "grader_fallback": False, "code": "scored"})


def test_run_episode_pin_verified_when_served_matches_pin():
    msg = SimpleNamespace(model=None, raw_data={
        "model": "openai/gpt-4o-mini", "_hidden_params": {"provider": "openai"}})
    rec = _stub_episode_with_messages([msg])
    assert rec["pin_verified"] is True and rec["pin_mismatch"] is False
    assert rec["code"] == "scored"
    assert rec["provider_pin"]["only"] == ["openai"]
    assert rec["pin_skipped_reason"] is None


def test_run_episode_pin_mismatch_flagged_code_unchanged():
    msg = SimpleNamespace(model=None, raw_data={
        "model": "anthropic/claude-3-5-sonnet",
        "_hidden_params": {"provider": "anthropic"}})
    rec = _stub_episode_with_messages([msg])
    assert rec["pin_verified"] is False and rec["pin_mismatch"] is True
    assert "anthropic" in rec["pin_mismatch_detail"]
    # Flagged, never silently treated as verified -- but code is unchanged.
    assert rec["code"] == "scored"
    assert rec["llm_args_agent"]["provider_pin"]["only"] == ["openai"]


def test_run_episode_pin_unknown_when_no_served_metadata():
    rec = _stub_episode_with_messages([])
    assert rec["pin_verified"] is None and rec["pin_mismatch"] is False
    assert "absent" in rec["pin_mismatch_detail"]


def test_run_episode_empty_vendor_pin_stamped_on_record():
    rec = _stub_episode_with_messages([], model="openrouter/gpt-4o-mini")
    assert rec["provider_pin"] is None
    assert "vendor segment" in rec["pin_skipped_reason"]
    assert rec["llm_args_agent"]["provider_pin"] is None
    assert "vendor segment" in rec["llm_args_agent"]["pin_skipped_reason"]
    assert rec["provider_pinning_attempt"]["attempted"] is False
    assert rec["pin_verified"] is None and rec["pin_mismatch"] is False


def test_run_episode_budget_termination_maps_to_budget_exceeded():
    task = SimpleNamespace(id="3")
    sim = SimpleNamespace(messages=[], termination_reason="max_steps",
                          agent_cost=0.0, user_cost=0.0)
    orch = SimpleNamespace(environment=_fake_env({"x": 1}), run=lambda: sim)
    rec = run_episode(
        task, "control", "openai/gpt-4o-mini", base_seed=5,
        orchestrator_factory=lambda *a: orch,
        snapshots_fn=lambda t: ({"x": 1}, {"x": 2}),
        score_fn=lambda s, t: {"reward": 0.0, "db_match": False, "error": None,
                               "grader_fallback": False, "code": "scored"})
    assert rec["code"] == "budget_exceeded"
    # Graded at kill-state (reward 0.0 present): counts in denominator,
    # tau2 convention - max_steps is an agent-loop failure, scored 0.
    assert denominator_eligible(rec["code"]) is True
    assert rec["reward"] == 0.0


# -- grader fallback flag -----------------------------------------------------

def test_score_grader_fallback_flagged_infra(monkeypatch):
    def fake_evaluate(*, strict_replay, **kw):
        if strict_replay:
            raise ValueError("strict replay diverged")
        return SimpleNamespace(
            reward=1.0, db_check=SimpleNamespace(db_match=True),
            reward_basis=["db_match"])

    ev_mod = types.ModuleType("tau2.evaluator.evaluator")
    ev_mod.EvaluationType = SimpleNamespace(ALL="ALL")
    ev_mod.evaluate_simulation = fake_evaluate
    modes_mod = types.ModuleType("tau2.orchestrator.modes")
    modes_mod.CommunicationMode = SimpleNamespace(HALF_DUPLEX="half")
    for name in ("tau2", "tau2.evaluator", "tau2.orchestrator"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        monkeypatch.setitem(sys.modules, name, pkg)
    monkeypatch.setitem(sys.modules, "tau2.evaluator.evaluator", ev_mod)
    monkeypatch.setitem(sys.modules, "tau2.orchestrator.modes", modes_mod)

    out = _score(SimpleNamespace(), SimpleNamespace())
    assert out["reward"] == 1.0
    assert out["grader_fallback"] is True
    assert out["code"] == "infra_error"
    assert denominator_eligible(out["code"]) is False
    assert "strict_replay=False" in out["error"]


def test_score_both_passes_fail_is_infra_with_no_reward(monkeypatch):
    def boom(**kw):
        raise RuntimeError("evaluator down")

    ev_mod = types.ModuleType("tau2.evaluator.evaluator")
    ev_mod.EvaluationType = SimpleNamespace(ALL="ALL")
    ev_mod.evaluate_simulation = boom
    modes_mod = types.ModuleType("tau2.orchestrator.modes")
    modes_mod.CommunicationMode = SimpleNamespace(HALF_DUPLEX="half")
    for name in ("tau2", "tau2.evaluator", "tau2.orchestrator"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        monkeypatch.setitem(sys.modules, name, pkg)
    monkeypatch.setitem(sys.modules, "tau2.evaluator.evaluator", ev_mod)
    monkeypatch.setitem(sys.modules, "tau2.orchestrator.modes", modes_mod)

    out = _score(SimpleNamespace(), SimpleNamespace())
    assert out["reward"] is None
    assert out["grader_fallback"] is True
    assert out["code"] == "infra_error"


# -- no-op control -------------------------------------------------------------

def test_noop_control_asserts_unsatisfied_and_reward_zero():
    rec = run_noop_control(initial={"x": 1, "y": "a"}, expected={"x": 2, "y": "a"})
    assert rec["arm"] == "noop_control"
    assert rec["code"] == "scored" and rec["oracle"] == "gold-derived"
    assert rec["contract_before"]["satisfied"] is False
    assert rec["contract_before"]["missing_effect"] == ["x"]
    assert rec["reward"] == 0.0 and rec["db_match"] is False
    assert rec["noop_control_passed"] is True
    assert rec["endpoint_class"] == "none_local_stub"
    assert rec["cost_usd"] == 0.0


def test_noop_control_requires_db_effect_task():
    with pytest.raises(ValueError, match="no gold DB effect"):
        run_noop_control(initial={"x": 1}, expected={"x": 1})


# -- summarize denominators -----------------------------------------------------

def test_summarize_excludes_infra_budget_and_grader_fallback():
    def ep(task, arm, reward, code="scored", error=None, **kw):
        d = {"task_id": task, "arm": arm, "reward": reward, "db_match": reward == 1.0,
             "code": code, "error": error, "cost_usd": 0.1,
             "contract_before": {"satisfied": reward == 1.0}, "contract_after": None,
             "reward_before_repair": reward, "repair_attempted": False,
             "repair_succeeded": None}
        d.update(kw)
        return d

    episodes = [
        ep("1", "control", 1.0),
        ep("1", "repair", 1.0),
        ep("2", "control", 0.0),
        ep("2", "repair", 1.0, code="infra_error", grader_fallback=True,
           reward_before_repair=0.0),
        ep("3", "control", None, code="budget_exceeded"),
        ep("3", "repair", None, code="infra_error", error="phase1: boom"),
    ]
    s = summarize(episodes)
    assert s["arms"]["control"]["n_episodes"] == 2
    assert s["arms"]["control"]["reward_mean"] == 0.5
    assert s["arms"]["repair"]["n_episodes"] == 1
    assert s["arms"]["repair"]["reward_mean"] == 1.0
    assert s["paired_mean_delta"] == 0.0  # only task 1 pair is fully scored
    assert s["by_code"] == {"scored": 3, "infra_error": 2, "budget_exceeded": 1}
    # Episodes without pin stamps (legacy) are unknown, never mismatches.
    assert s["pin_mismatch_count"] == 0
    assert s["pin_unknown_count"] == len(episodes)


def test_summarize_reports_pin_mismatch_count():
    def ep(task, **kw):
        d = {"task_id": task, "arm": "control", "reward": 1.0, "db_match": True,
             "code": "scored", "error": None, "cost_usd": 0.0,
             "contract_before": {"satisfied": True}}
        d.update(kw)
        return d
    episodes = [
        ep("1", pin_verified=True, pin_mismatch=False),
        ep("2", pin_verified=False, pin_mismatch=True),   # code stays scored
        ep("3", pin_verified=None, pin_mismatch=False),
    ]
    s = summarize(episodes)
    assert s["pin_mismatch_count"] == 1
    assert s["pin_verified_count"] == 1
    assert s["pin_unknown_count"] == 1
    assert s["arms"]["control"]["pin_mismatch_count"] == 1
    assert s["arms"]["control"]["n_episodes"] == 3  # flag does not change code


# -- select_tasks full pass -------------------------------------------------------

def test_select_tasks_full_pass_skipped_complete(monkeypatch):
    import benchmark.live_repair.gold_contracts as gc

    diff_ids = {"0", "2"}
    monkeypatch.setattr(gc, "expected_snapshots",
                        lambda t: ({"x": 0}, {"x": 1} if str(t.id) in diff_ids
                                   else {"x": 0}))
    tasks = [SimpleNamespace(id=str(i)) for i in range(6)]
    chosen, skipped = select_tasks(tasks, 1, None)
    assert [t.id for t in chosen] == ["0"]
    # Cap fills at task 0, but the skipped list covers the whole universe.
    assert skipped == ["1", "3", "4", "5"]


def test_select_tasks_explicit_ids_dedupe_and_override_num_tasks(monkeypatch):
    import benchmark.live_repair.gold_contracts as gc

    monkeypatch.setattr(gc, "expected_snapshots",
                        lambda t: ({"x": 0}, {"x": 1}))
    tasks = [SimpleNamespace(id=str(i)) for i in range(6)]
    # num_tasks=1 must NOT silently truncate explicit ids; duplicates deduped.
    chosen, _ = select_tasks(tasks, 1, ["2", "2", "1", "2"])
    assert [t.id for t in chosen] == ["2", "1"]


def test_select_tasks_explicit_ids_truncate_only_at_hard_cap(monkeypatch, capsys):
    import benchmark.live_repair.gold_contracts as gc

    monkeypatch.setattr(gc, "expected_snapshots",
                        lambda t: ({"x": 0}, {"x": 1}))
    tasks = [SimpleNamespace(id=str(i)) for i in range(30)]
    chosen, _ = select_tasks(tasks, 5, [str(i) for i in range(25)])
    assert len(chosen) == 20  # MAX_TASKS_HARD, loudly
    assert "truncated at hard cap" in capsys.readouterr().out


# -- main()-level integration (stubbed tau2 bootstrap / tasks / episodes) ----------

def _stub_main_env(monkeypatch, task_ids=("1", "2", "3")):
    """Stub run_pilot.main's tau2 touchpoints so it runs fully offline.

    Returns (calls, tasks): ``calls`` records stub run_episode invocations.
    Stubs: tau2_bootstrap.bootstrap/tau2_file, tau2.runner.helpers.get_tasks
    (fake sys.modules), gold expected_snapshots (all tasks have a diff),
    and repair_runner.run_episode (scored stub episode with full identity).
    """
    import benchmark.live_repair.gold_contracts as gc
    import benchmark.live_repair.repair_runner as rr
    import benchmark.live_repair.tau2_bootstrap as tb

    tasks = [SimpleNamespace(id=str(i)) for i in range(1, 9)]
    calls = []

    def fake_bootstrap(tau2_src=None):
        return {"tau2_src": "stub-tau2-src", "tau2_src_exists": True,
                "key_names_present": ["OPENROUTER_API_KEY"],
                "tau2_version": {"git_commit": "stubsha",
                                 "metadata_versions": {"tau2": "stub"}},
                "airline_file_sha256": {"policy.md": "stubpolicy"}}

    monkeypatch.setattr(tb, "bootstrap", fake_bootstrap)
    monkeypatch.setattr(tb, "tau2_file", lambda: "stub-tau2/__init__.py")

    helpers = types.ModuleType("tau2.runner.helpers")
    helpers.get_tasks = lambda task_set_name=None, task_split_name=None: list(tasks)
    for name in ("tau2", "tau2.runner"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        monkeypatch.setitem(sys.modules, name, pkg)
    monkeypatch.setitem(sys.modules, "tau2.runner.helpers", helpers)

    diff = lambda t: ({"x": 0}, {"x": 1})  # noqa: E731 - every task has a gold diff
    monkeypatch.setattr(gc, "expected_snapshots", diff)
    monkeypatch.setattr(rr, "expected_snapshots", diff)

    def stub_run_episode(task, arm, model, seed=None, **kw):
        calls.append({"task_id": str(task.id), "arm": arm, "model": model, "kw": kw})
        base = kw.get("base_seed", seed or 0)
        trial = kw.get("trial", 0)
        return {
            "task_id": str(task.id), "arm": arm, "model": model,
            "base_seed": base, "trial": trial,
            "derived_seed": derived_seed(base, str(task.id), arm, trial),
            "seed": derived_seed(base, str(task.id), arm, trial),
            "config_hash": kw.get("config_hash"),
            "task_set_hash": kw.get("task_set_hash"),
            "code": "scored", "error": None, "reward": 1.0, "db_match": True,
            "cost_usd": 0.01,
            "contract_before": {"satisfied": True},
            "contract_after": None,
            "reward_before_repair": 1.0,
            "repair_attempted": False, "repair_succeeded": None,
            "pin_verified": True, "pin_mismatch": False,
            "llm_args_agent": build_llm_args(model, pin_provider=kw.get("pin_provider", True)),
            "llm_args_user": build_llm_args(model, pin_provider=kw.get("pin_provider", True)),
        }

    monkeypatch.setattr(rr, "run_episode", stub_run_episode)
    return calls, tasks


def test_main_resume_skips_done_and_changed_model_mismatch_archives(
        tmp_path, monkeypatch):
    """main()-level resume integration (REVIEW_tests G1): stubbed tau2
    bootstrap/get_tasks/run_episode, no API calls. Run 1 writes 3 episodes;
    run 2 (same config, --resume) makes zero stub calls; run 3 (changed
    model, --resume) mismatch-counts the old episodes, archives them to a
    sidecar instead of destroying them, and re-runs."""
    from benchmark.live_repair.run_pilot import main

    calls, _tasks = _stub_main_env(monkeypatch)
    out = tmp_path / "pilot.json"
    argv = ["--task-ids", "1,2,3", "--arms", "control", "--out", str(out),
            "--seed", "12345"]

    assert main(argv) == 0
    assert len(calls) == 3
    first = json.loads(out.read_text(encoding="utf-8"))
    assert len(first["episodes"]) == 3
    assert first["meta"]["task_ids_truncation"]["truncated"] is False
    cfg1 = first["meta"]["config_hash"]

    calls.clear()
    assert main(argv + ["--resume"]) == 0
    assert calls == []  # done episodes skipped, not re-run (paid) again
    second = json.loads(out.read_text(encoding="utf-8"))
    assert len(second["episodes"]) == 3
    assert second["meta"]["resume"]["kept_count"] == 3
    assert second["meta"]["resume"]["mismatch_count"] == 0
    assert second["meta"]["config_hash"] == cfg1

    calls.clear()
    argv3 = ["--task-ids", "1,2,3", "--arms", "control", "--out", str(out),
             "--seed", "12345", "--model", "openrouter/google/gemini-2.5-flash",
             "--resume"]
    assert main(argv3) == 0
    assert len(calls) == 3  # changed model: all re-run under the new config
    third = json.loads(out.read_text(encoding="utf-8"))
    assert third["meta"]["config_hash"] != cfg1
    assert len(third["episodes"]) == 3
    assert all(e["config_hash"] == third["meta"]["config_hash"]
               for e in third["episodes"])
    assert third["meta"]["resume"]["mismatch_count"] == 3
    assert len(third["meta"]["resume"]["mismatch_keys"]) == 3
    assert all(len(k) == 4 for k in third["meta"]["resume"]["mismatch_keys"])
    # Dropped prior episodes archived, not destroyed by the first write.
    archive = tmp_path / "pilot.json.resume-dropped.json"
    assert archive.exists()
    dropped = json.loads(archive.read_text(encoding="utf-8"))
    assert dropped["prior_config_hash"] == cfg1
    assert len(dropped["mismatch"]) == 3
    assert third["meta"]["resume"]["dropped_archive_path"] == str(archive)


def test_main_dry_run_and_noop_control_make_no_episode_calls(tmp_path, monkeypatch):
    """REVIEW_tests G2 at main() level: --dry-run writes 0 episodes and never
    calls the episode runner; --noop-control runs the local stub only."""
    from benchmark.live_repair.run_pilot import main

    calls, _tasks = _stub_main_env(monkeypatch)
    out = tmp_path / "dry.json"
    assert main(["--task-ids", "1,2", "--arms", "control", "--out", str(out),
                 "--dry-run"]) == 0
    assert calls == []
    assert json.loads(out.read_text(encoding="utf-8"))["episodes"] == []

    out2 = tmp_path / "noop.json"
    assert main(["--task-ids", "1", "--arms", "control", "--out", str(out2),
                 "--noop-control"]) == 0
    assert calls == []  # noop control is the local scripted stub, no runner
    noop = json.loads(out2.read_text(encoding="utf-8"))
    assert noop["episodes"][0]["arm"] == "noop_control"
    assert noop["episodes"][0]["noop_control_passed"] is True
    assert noop["meta"]["status"] == "noop-control-passed"


# -- atomic writes ------------------------------------------------------------------

def test_atomic_write_json_success_leaves_no_temp(tmp_path):
    out = tmp_path / "sub" / "run.json"
    atomic_write_json(out, {"a": 1})
    assert json.loads(out.read_text(encoding="utf-8")) == {"a": 1}
    assert list(out.parent.glob(".*.tmp*")) == []


def test_atomic_write_json_crash_leaves_previous_file_intact(tmp_path, monkeypatch):
    out = tmp_path / "run.json"
    atomic_write_json(out, {"a": 1})
    good = out.read_bytes()

    def dying_replace(src, dst):
        raise OSError("simulated crash during atomic rename")

    monkeypatch.setattr(os, "replace", dying_replace)
    with pytest.raises(OSError):
        atomic_write_json(out, {"a": 2})
    assert out.read_bytes() == good
    assert list(tmp_path.glob(".*.tmp*")) == []


def test_pilot_manifest_flush_is_atomic_and_shaped(tmp_path, monkeypatch):
    out = tmp_path / "pilot.json"
    manifest = PilotManifest(
        harness_name="live_repair_pilot", harness_version="0.4.0",
        model="m", budgets=Budget(max_cost_usd=8.0), output_path=str(out))
    manifest.meta = {"model": "m", "config_hash": "abc"}
    manifest.episodes = [{"task_id": "1", "code": "scored"}]
    manifest.pilot_summary = {"arms": {}}
    manifest.flush(out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["meta"]["config_hash"] == "abc"
    assert payload["episodes"][0]["task_id"] == "1"
    assert list(tmp_path.glob(".*.tmp*")) == []

    good = out.read_bytes()
    monkeypatch.setattr(os, "replace",
                        lambda s, d: (_ for _ in ()).throw(OSError("crash")))
    with pytest.raises(OSError):
        manifest.flush(out)
    assert out.read_bytes() == good
    assert list(tmp_path.glob(".*.tmp*")) == []


# -- bootstrap version info ------------------------------------------------------------

def test_tau2_version_info_tolerates_non_git_dir(tmp_path):
    from benchmark.live_repair.tau2_bootstrap import tau2_version_info

    info = tau2_version_info(tmp_path / "src")
    assert info["git_commit"] is None
    assert isinstance(info["metadata_versions"], dict)
