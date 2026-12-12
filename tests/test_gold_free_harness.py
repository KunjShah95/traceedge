"""Wave-2 harness tests: environment locking + gold-free LLM pinning.

Covers audit sections 13/17 items implemented in benchmark/gold_free_contracts.py
and pyproject.toml: provider routing pin + full request-body recording, served
model recording, per-task incremental cache flush + resume, pre-call budget
reserve (BUDGET_EXCEEDED), fail-loud task-set equality in build_specs,
reconciliation counts, and a leakage test that synthesize_* inputs contain no
forbidden (gold) keys/values. LLM calls are mocked (fake urlopen / fake
synthesize_fn) -- no network, no API key needed.
"""
import inspect
import json
import tomllib
from pathlib import Path

import benchmark.gold_free_contracts as gf
import pytest

ROOT = Path(__file__).resolve().parents[1]

AIRLINE_POLICY = (
    "flight can be cancelled if: booking was made within the last 24 hrs. "
    "Current time 2024-05-15."
)
INSTRUCTION = "You want to cancel reservation EHGLP3. You booked it this morning."
MODEL = "google/gemini-2.5-flash-lite"
PRICING = {"prompt": 1e-7, "completion": 4e-7}
SECRET = "sk-or-TESTSECRETKEY-not-real"


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen_factory(captured, served_model="google/gemini-2.5-flash-lite-20250617",
                          provider="Google"):
    def fake_urlopen(req, timeout=None):
        captured["data"] = json.loads(req.data.decode())
        captured["authorization"] = req.get_header("Authorization")
        payload = {
            "model": served_model,
            "provider": provider,
            "choices": [{"message": {"content": json.dumps({
                "postconditions": ["absent reservations.EHGLP3"],
                "abstain_reasons": [],
            })}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10,
                      "total_tokens": 110, "cost": 0.0001},
        }
        return _FakeResponse(payload)
    return fake_urlopen


# ------------------------------------------------------------------- Part A --
def test_pyproject_requires_python_capped_and_bench_extras():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    req = data["project"]["requires-python"]
    assert ">=3.11" in req and "<3.14" in req
    extras = data["project"]["optional-dependencies"]
    # tau2: sierra tau2-bench v1.0.1 (project name tau2, needs >=3.12)
    assert any("tau2-bench@v1.0.1" in dep for dep in extras["tau2"])
    # agentdojo: no upstream v1.0.1 tag exists; checkout is 0.1.35-post pinned
    # by commit SHA (see pyproject comment). Extra must reference agentdojo.
    assert any("agentdojo" in dep and ("089ed468" in dep or "0.1.35" in dep)
               for dep in extras["agentdojo"])
    # core deps unchanged in semantics
    assert data["project"]["dependencies"] == ["pydantic>=2.0", "PyYAML>=6.0"]


def test_lockfile_present():
    uv_lock = ROOT / "uv.lock"
    requirements_lock = ROOT / "requirements-lock.txt"
    assert uv_lock.exists() or requirements_lock.exists(), \
        "expected uv.lock (uv available) or requirements-lock.txt"
    if uv_lock.exists():
        text = uv_lock.read_text(encoding="utf-8")
        assert "traceedge" in text and "tau2" in text


# ------------------------------------------------------- provider pinning --
def test_provider_pin_derived_from_model_prefix():
    assert gf.provider_pin_for_model("google/gemini-2.5-flash-lite") == \
        {"order": ["Google"], "allow_fallbacks": False}
    assert gf.provider_pin_for_model("openai/gpt-4o-mini")["order"] == ["OpenAI"]
    # unknown prefix: pin to the prefix itself, still no fallbacks
    assert gf.provider_pin_for_model("custom/model-x") == \
        {"order": ["custom"], "allow_fallbacks": False}
    # explicit override wins
    assert gf.provider_pin_for_model("google/x", {"only": ["vertex"]}) == {"only": ["vertex"]}


def test_synthesize_llm_pins_provider_records_served_and_request_body(monkeypatch):
    captured = {}
    monkeypatch.setattr(gf.urllib.request, "urlopen", _fake_urlopen_factory(captured))
    spec, meta = gf.synthesize_llm("airline", INSTRUCTION, AIRLINE_POLICY,
                                   api_key=SECRET, model=MODEL, pricing=PRICING)
    # request sent: provider pin present, key only in the Authorization header
    assert captured["data"]["provider"] == {"order": ["Google"], "allow_fallbacks": False}
    assert captured["authorization"] == f"Bearer {SECRET}"
    assert SECRET not in json.dumps(captured["data"])
    # full request body recorded in spec + meta, identical to what was sent
    assert spec["request_body"] == captured["data"]
    assert meta["request_body"] == captured["data"]
    assert SECRET not in json.dumps(spec["request_body"])
    # requested model kept, served model/provider recorded separately
    assert spec["requested_model"] == MODEL and spec["model"] == MODEL
    assert spec["served_model"] == "google/gemini-2.5-flash-lite-20250617"
    assert spec["provider"] == "Google"
    assert meta["served_model"] == spec["served_model"]
    # pricing snapshot stamped with model ids + prices used
    snap = spec["pricing_snapshot"]
    assert snap["requested_model"] == MODEL
    assert snap["served_model"] == spec["served_model"]
    assert snap["pricing_per_token_usd"] == PRICING
    assert snap["cost_usd"] == pytest.approx(0.0001)
    assert spec["postconditions"] == ["absent reservations.EHGLP3"]
    assert spec["prompt_sha256"] == gf.prompt_sha256(
        gf.build_llm_prompt("airline", INSTRUCTION, AIRLINE_POLICY))


def test_extract_served_model_provider_fallbacks():
    assert gf.extract_served_model_provider({"model": "m1"}) == ("m1", None)
    assert gf.extract_served_model_provider(
        {"model": "m1", "choices": [{"provider": "Google"}]}) == ("m1", "Google")
    assert gf.extract_served_model_provider(
        {"model": "m1", "provider": "Top", "choices": [{"provider": "Google"}]}) == ("m1", "Top")


# ------------------------------------------------------------ budget guard --
def test_precall_reserve_and_budget_stop_reason():
    prompt = "x" * 400  # ~100 est. tokens
    reserve = gf.precall_reserve_usd(prompt, 400, {"prompt": 0.001, "completion": 0.002})
    assert reserve == pytest.approx(100 * 0.001 + 400 * 0.002)
    # Pure arithmetic on missing prices is 0 by construction; the guard
    # is that run_llm_synthesis *refuses* to call with unknown pricing
    # (see test_unknown_pricing_refuses_call_with_budget_stamp).
    assert gf.precall_reserve_usd(prompt, 400, None) == 0.0
    assert gf.pricing_is_unknown(None) and gf.pricing_is_unknown({})
    assert gf.pricing_is_unknown({"prompt": 0.001})
    assert gf.pricing_is_unknown({"prompt": None, "completion": 0.002})
    assert not gf.pricing_is_unknown({"prompt": 0.0, "completion": 0.0})  # catalogued free
    assert not gf.pricing_is_unknown(PRICING)
    assert gf.budget_stop_reason(0.0, 0.1, 1.0) is None
    stop = gf.budget_stop_reason(0.95, 0.1, 1.0)
    assert stop is not None and stop.startswith(gf.BUDGET_EXCEEDED)


def test_unknown_pricing_refuses_call_with_budget_stamp(tmp_path):
    calls = []

    def forbidden_fn(*args, **kwargs):
        calls.append(1)
        raise AssertionError("must not call LLM with unknown pricing")

    picked = [("airline", "0")]
    texts = {picked[0]: INSTRUCTION}
    policies = {"airline": AIRLINE_POLICY}
    for bad_pricing in (None, {}, {"prompt": 1e-7}):
        specs, entries, meta, failures = gf.run_llm_synthesis(
            picked, texts, policies, api_key="k", model=MODEL, pricing=bad_pricing,
            cache_path=tmp_path / "cache.jsonl", synthesize_fn=forbidden_fn)
        assert calls == []
        assert specs == {} and entries == [] and failures == {}
        assert meta["unknown_pricing"] is True
        assert meta["stopped"].startswith(gf.BUDGET_EXCEEDED)
        assert "unknown_pricing" in meta["stopped"]


def test_budget_check_happens_before_any_call(tmp_path):
    calls = []

    def forbidden_fn(*args, **kwargs):
        calls.append(1)
        raise AssertionError("synthesize_fn must not be called when budget reserve fails")

    picked = [("airline", "0")]
    texts = {picked[0]: INSTRUCTION}
    policies = {"airline": AIRLINE_POLICY}
    expensive = {"prompt": 0.01, "completion": 0.01}  # reserve >> budget below
    specs, entries, meta, failures = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=MODEL, pricing=expensive,
        cache_path=tmp_path / "cache.jsonl", budget_usd=0.001,
        synthesize_fn=forbidden_fn)
    assert calls == []
    assert specs == {} and entries == [] and failures == {}
    assert meta["stopped"].startswith(gf.BUDGET_EXCEEDED)
    assert not (tmp_path / "cache.jsonl").exists()


# ------------------------------------------------- incremental cache/resume --
def _fake_spec(domain, task_id, instruction_text, policy_text):
    prompt = gf.build_llm_prompt(domain, instruction_text, policy_text)
    return {
        "domain": domain, "source": "llm", "model": MODEL,
        "requested_model": MODEL, "served_model": MODEL + "-served",
        "provider": "Google",
        "provider_pin": {"order": ["Google"], "allow_fallbacks": False},
        "provider_pin_slug": gf.provider_pin_slug(
            {"order": ["Google"], "allow_fallbacks": False}, MODEL),
        "model_provider_pin_id": gf.llm_model_pin_id(
            MODEL, {"order": ["Google"], "allow_fallbacks": False}),
        # Mirrors synthesize_llm's recorded body, provider pin included
        # (the old fake omitted it, making the cache assert vacuous).
        "request_body": {"model": MODEL, "provider": {"order": ["Google"], "allow_fallbacks": False},
                         "messages": [{"role": "user", "content": prompt}]},
        "pricing_snapshot": {"requested_model": MODEL, "served_model": MODEL + "-served",
                             "provider": "Google", "pricing_per_token_usd": PRICING,
                             "cost_usd": 0.0002, "currency": "USD"},
        "prompt_sha256": gf.prompt_sha256(prompt),
        "postconditions": ["absent reservations.EHGLP3"], "abstain": False,
        "raw_response": "{}", "usage": {"cost": 0.0002},
    }


def test_incremental_cache_flush_and_resume(tmp_path):
    cache_path = tmp_path / "gold_free_llm_cache.jsonl"
    picked = [("airline", "0"), ("airline", "1")]
    texts = {k: INSTRUCTION for k in picked}
    policies = {"airline": AIRLINE_POLICY}
    flushed_counts_seen_during_calls = []

    def fake_fn(domain, instruction_text, policy_text, **kwargs):
        # by the 2nd call the 1st result must already be flushed to disk
        if cache_path.exists():
            flushed_counts_seen_during_calls.append(
                len(cache_path.read_text(encoding="utf-8").strip().splitlines()))
        fake_fn.calls += 1  # task id from call order (picked order is the loop order)
        task_id = picked[fake_fn.calls - 1][1]
        spec = _fake_spec(domain, task_id, instruction_text, policy_text)
        return spec, {"cost_usd": 0.0002, "served_model": spec["served_model"],
                      "provider": "Google", "request_body": spec["request_body"],
                      "pricing_snapshot": spec["pricing_snapshot"]}
    fake_fn.calls = 0

    specs, entries, meta, failures = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=MODEL, pricing=PRICING,
        cache_path=cache_path, synthesize_fn=fake_fn)
    assert failures == {} and len(specs) == 2 and meta["resumed_from_cache"] == 0
    # incremental flush: during the 2nd call, 1 entry was already on disk
    assert flushed_counts_seen_during_calls == [1]
    lines = cache_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    for line in lines:
        entry = json.loads(line)
        assert entry["prompt_sha256"] and entry["served_model"]
        # REVIEW_tests H5: unconditional assert (fake body now carries the
        # pin). A conditional `... if "provider" in body else True` never
        # fired and would pass with the pin deleted from cached bodies.
        assert entry["request_body"]["provider"] == {"order": ["Google"], "allow_fallbacks": False}
        # Served-model/provider extraction on fields the fake payload
        # actually contains (model/provider at top level of the entry).
        assert entry["served_model"] == MODEL + "-served"
        assert entry["provider"] == "Google"
        assert entry["spec"]["served_model"] == MODEL + "-served"
        assert entry["spec"]["provider"] == "Google"
        assert entry["model"] == MODEL and entry["requested_model"] == MODEL
        assert entry["cache_key"][3] == MODEL  # model is part of the key
        assert entry["spec"]["model_provider_pin_id"] == entry["model_provider_pin_id"]
        assert entry["pricing_snapshot"]["requested_model"] == MODEL
        assert entry["spec"]["prompt_sha256"] == entry["prompt_sha256"]

    # resume: same cache -> no synthesize calls at all, specs identical
    def exploding_fn(*args, **kwargs):
        raise AssertionError("resume must skip completed tasks")

    specs2, entries2, meta2, failures2 = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=MODEL, pricing=PRICING,
        cache_path=cache_path, synthesize_fn=exploding_fn)
    assert failures2 == {} and entries2 == []
    assert meta2["resumed_from_cache"] == 2
    assert specs2 == specs
    # no duplicate lines appended on resume
    assert len(cache_path.read_text(encoding="utf-8").strip().splitlines()) == 2

    # changed prompt (different instruction) => different cache key => re-synthesised
    texts_changed = {k: INSTRUCTION + " (changed)" for k in picked}
    fake_fn.calls = 0
    specs3, entries3, meta3, failures3 = gf.run_llm_synthesis(
        picked, texts_changed, policies, api_key="k", model=MODEL, pricing=PRICING,
        cache_path=cache_path, synthesize_fn=fake_fn)
    assert failures3 == {}
    assert meta3["resumed_from_cache"] == 0 and len(entries3) == 2


# ------------------------------------------------------------- leakage test --
def test_synthesize_inputs_contain_no_forbidden_keys_or_values(monkeypatch):
    forbidden_sentinels = ["ZZZZZZ", "GOLDONLYACTION", "hidden-init-999", "0.987654"]
    task = {
        "user_scenario": {"instructions": {
            "reason_for_call": INSTRUCTION,
            "known_info": "You are Emma Kim.",
            "task_instructions": "GOLDONLYACTION simulator trap ZZZZZZ"}},
        "evaluation_criteria": {"actions": [{"name": "GOLDONLYACTION",
                                              "arguments": {"reservation_id": "ZZZZZZ"}}],
                                "reward_info": {"reward": 0.987654}},
        "initial_state": {"initialization_data": {"x": "hidden-init-999"},
                          "initialization_actions": [{"func_name": "GOLDONLYACTION"}]},
        "ticket": None,
    }
    text = gf.extract_instruction_text(task)
    for sentinel in forbidden_sentinels:
        assert sentinel not in text

    # heuristic synthesis path: inputs are the extracted text + policy only
    hspec = gf.synthesize_heuristic("airline", text, AIRLINE_POLICY)
    for sentinel in forbidden_sentinels:
        assert sentinel not in json.dumps(hspec)

    # llm synthesis path: captured prompt/body must contain no forbidden values
    captured = {}
    monkeypatch.setattr(gf.urllib.request, "urlopen", _fake_urlopen_factory(captured))
    lspec, _meta = gf.synthesize_llm("airline", text, AIRLINE_POLICY,
                                     api_key=SECRET, model=MODEL, pricing=PRICING)
    prompt_sent = captured["data"]["messages"][0]["content"]
    for sentinel in forbidden_sentinels:
        assert sentinel not in prompt_sent
        assert sentinel not in json.dumps(lspec["request_body"])


def test_synthesize_signatures_take_no_task_dict():
    # structural leakage guard: synthesize_* accept only (domain, whitelisted
    # instruction text, policy text) -- there is no parameter through which a
    # gold/task dict could be passed.
    for fn in (gf.synthesize_heuristic, gf.synthesize_llm):
        params = list(inspect.signature(fn).parameters)
        assert params[:3] == ["domain", "instruction_text", "policy_text"]
        assert "task" not in params


# ------------------------------------------- build_specs task-set equality --
def _write_model_file(path: Path, task_ids):
    data = {
        "info": {"environment_info": {"policy": AIRLINE_POLICY}},
        "tasks": [{"id": tid,
                   "user_scenario": {"instructions": {
                       "reason_for_call": INSTRUCTION,
                       "known_info": "You are Emma Kim."}}}
                  for tid in task_ids],
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def test_build_specs_fails_loud_on_task_set_mismatch(tmp_path):
    _write_model_file(tmp_path / "modelA_airline_default_x.json", [0, 1, 2])
    _write_model_file(tmp_path / "modelB_airline_default_x.json", [0, 1, 3])
    with pytest.raises(ValueError, match="task-set mismatch"):
        gf.build_specs(tmp_path, ["airline"])


def test_build_specs_equal_task_sets_ok(tmp_path):
    _write_model_file(tmp_path / "modelA_airline_default_x.json", [0, 1])
    _write_model_file(tmp_path / "modelB_airline_base_x.json", [1, 0])
    specs, policies = gf.build_specs(tmp_path, ["airline"])
    assert set(specs) == {("airline", "0"), ("airline", "1")}
    assert policies["airline"] == AIRLINE_POLICY
    assert specs[("airline", "0")]["abstain"] is False


# -------------------------------------------------------- reconciliation --
def test_reconciliation_counts_funnel():
    rec = gf.reconciliation_counts(runs_total=100, covered=40, with_gold=35,
                                   scored_vs_gold=35, scored_vs_db_match=38)
    assert rec == {
        "runs_total_attempted": 100,
        "runs_covered_by_nonabstain_spec": 40,
        "runs_with_gold_verdict_among_covered": 35,
        "runs_scored_vs_gold_contract": 35,
        "runs_scored_vs_tau2_db_match": 38,
    }


def test_load_llm_cache_missing_file(tmp_path):
    assert gf.load_llm_cache(tmp_path / "nope.jsonl") == {}


# --------------------------------------------- B5: cache key includes model/pin --
def test_llm_cache_key_includes_model_and_pin_slug():
    base = gf.llm_cache_key("airline", "0", "psha", MODEL)
    other_model = gf.llm_cache_key("airline", "0", "psha", "openai/gpt-4o-mini")
    other_pin = gf.llm_cache_key("airline", "0", "psha", MODEL, {"order": ["Vertex"], "allow_fallbacks": False})
    assert base != other_model and base != other_pin
    assert base[3] == MODEL and "Google" in base[4]
    assert gf.llm_cache_key("airline", "0", "psha", MODEL) == base


def _fake_spec_for_model(domain, task_id, instruction_text, policy_text, model, pin):
    spec = _fake_spec(domain, task_id, instruction_text, policy_text)
    spec.update({
        "model": model, "requested_model": model, "served_model": model + "-served",
        "provider_pin": pin, "provider_pin_slug": gf.provider_pin_slug(pin, model),
        "model_provider_pin_id": gf.llm_model_pin_id(model, pin),
        "request_body": {**spec["request_body"], "model": model, "provider": pin},
        "pricing_snapshot": {**spec["pricing_snapshot"], "requested_model": model,
                             "served_model": model + "-served", "provider_pin": pin},
    })
    return spec


def test_cache_foreign_model_or_pin_not_reused_and_counted(tmp_path):
    cache_path = tmp_path / "cache.jsonl"
    picked = [("airline", "0"), ("airline", "1")]
    texts = {k: INSTRUCTION for k in picked}
    policies = {"airline": AIRLINE_POLICY}

    def make_fn(model, pin, calls):
        def fake_fn(domain, instruction_text, policy_text, **kwargs):
            calls.append((domain, kwargs.get("model")))
            spec = _fake_spec_for_model(domain, "0", instruction_text, policy_text, model, pin)
            return spec, {"cost_usd": 0.0002, "served_model": spec["served_model"],
                          "provider": spec.get("provider"), "request_body": spec["request_body"],
                          "provider_pin": pin, "pricing_snapshot": spec["pricing_snapshot"]}
        return fake_fn

    google_pin = {"order": ["Google"], "allow_fallbacks": False}
    calls1: list = []
    specs1, _e1, meta1, _f1 = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=MODEL, pricing=PRICING,
        cache_path=cache_path, synthesize_fn=make_fn(MODEL, google_pin, calls1))
    assert len(calls1) == 2 and meta1["cache_skipped_foreign_entries"] == 0

    # Different model, same prompt: must NOT reuse the Google specs.
    other_model = "openai/gpt-4o-mini"
    openai_pin = {"order": ["OpenAI"], "allow_fallbacks": False}
    calls2: list = []
    specs2, entries2, meta2, failures2 = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=other_model, pricing=PRICING,
        cache_path=cache_path, synthesize_fn=make_fn(other_model, openai_pin, calls2))
    assert failures2 == {} and len(calls2) == 2 and meta2["resumed_from_cache"] == 0
    assert meta2["cache_skipped_foreign_entries"] == 2
    assert len(meta2["cache_skipped_foreign_entry_keys"]) == 2
    assert all(s["requested_model"] == other_model for s in specs2.values())
    assert all(s["provider_pin"] == openai_pin for s in specs2.values())

    # Same model again: resumes the new model's entries, no calls.
    calls3: list = []
    specs3, _e3, meta3, _f3 = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=other_model, pricing=PRICING,
        cache_path=cache_path, synthesize_fn=make_fn(other_model, openai_pin, calls3))
    assert calls3 == [] and meta3["resumed_from_cache"] == 2 and specs3 == specs2

    # Same model, different pin: also a miss, foreign entries stamped.
    alt_pin = {"order": ["OpenAI-Alt"], "allow_fallbacks": False}
    calls4: list = []
    gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=other_model, pricing=PRICING,
        provider_pin=alt_pin, cache_path=cache_path,
        synthesize_fn=make_fn(other_model, alt_pin, calls4))
    assert len(calls4) == 2

    # load_llm_cache with an expected identity excludes foreign entries.
    only_google = gf.load_llm_cache(cache_path, model=MODEL)
    assert only_google and all(k[3] == MODEL for k in only_google)


def test_per_task_failure_records_failure_and_continues(tmp_path):
    picked = [("airline", "0"), ("airline", "1")]
    texts = {k: INSTRUCTION for k in picked}
    policies = {"airline": AIRLINE_POLICY}
    calls = {"n": 0}

    def flaky_fn(domain, instruction_text, policy_text, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("provider exploded")
        spec = _fake_spec(domain, "1", instruction_text, policy_text)
        return spec, {"cost_usd": 0.0002, "served_model": spec["served_model"],
                      "provider": "Google", "request_body": spec["request_body"],
                      "provider_pin": spec["provider_pin"],
                      "pricing_snapshot": spec["pricing_snapshot"]}

    specs, entries, meta, failures = gf.run_llm_synthesis(
        picked, texts, policies, api_key="k", model=MODEL, pricing=PRICING,
        cache_path=tmp_path / "cache.jsonl", synthesize_fn=flaky_fn)
    # First task failed -> failure entry; second task still synthesised.
    assert set(failures) == {"airline:0"} and "RuntimeError" in failures["airline:0"]
    assert set(specs) == {("airline", "1")} and len(entries) == 1


def test_load_llm_cache_skips_corrupt_lines(tmp_path):
    cache_path = tmp_path / "cache.jsonl"
    prompt = gf.build_llm_prompt("airline", INSTRUCTION, AIRLINE_POLICY)
    good = {
        "domain": "airline", "task_id": "0", "model": MODEL, "requested_model": MODEL,
        "provider_pin": {"order": ["Google"], "allow_fallbacks": False},
        "prompt_sha256": gf.prompt_sha256(prompt), "spec": {"postconditions": []},
    }
    cache_path.write_text(
        "not json\n" + json.dumps(good) + "\n" + '{"missing": "keys"}\n',
        encoding="utf-8")
    cache = gf.load_llm_cache(cache_path, model=MODEL)
    assert len(cache) == 1  # corrupt + malformed skipped, good kept
    specs, _e, meta, _f = gf.run_llm_synthesis(
        [("airline", "0")], {("airline", "0"): INSTRUCTION}, {"airline": AIRLINE_POLICY},
        api_key="k", model=MODEL, pricing=PRICING, cache_path=cache_path,
        synthesize_fn=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call expected")))
    assert meta["resumed_from_cache"] == 1 and meta["cache_corrupt_lines_skipped"] == 2


def test_evaluate_specs_missing_task_and_replay_failure_are_infra_rows(tmp_path, monkeypatch):
    pytest.importorskip("tau2", reason="needs tau2-bench installed: pip install -e \".[tau2]\"")
    # Fake tau2 contracts plumbing: one sim references a task absent from
    # the file (task_lookup), one replay returns infra_error. Neither may
    # abort evaluate_specs; both must land as infra rows (review M5).
    import benchmark.tau2_contracts as tau2c

    def fake_factory(domain):
        def get_environment():
            raise AssertionError("get_environment must not be reached for infra rows")

        return get_environment

    def fake_replay_with_status(get_environment, init_data, init_actions, messages):
        return None, {"replay_status": "infra_error", "primary_error": "boom-primary",
                      "fallback_error": "boom-fallback", "fallback_tool_error_count": 0,
                      "fallback_tool_errors": []}

    monkeypatch.setattr(tau2c, "_environment_factory", fake_factory)
    monkeypatch.setattr(tau2c, "_replay_agent_state_with_status", fake_replay_with_status)
    monkeypatch.setattr(tau2c, "_db_snapshot", lambda agent: {})

    results = {
        "info": {"agent_info": {"llm": "fake-model"},
                 "environment_info": {"policy": AIRLINE_POLICY}},
        "tasks": [{"id": 0, "initial_state": {}}],
        "simulations": [
            {"task_id": 99, "trial": 0, "messages": [], "reward_info": {}},
            {"task_id": 0, "trial": 0, "messages": [], "reward_info": {}},
        ],
    }
    (tmp_path / "m_airline_default_x.json").write_text(json.dumps(results), encoding="utf-8")
    specs = {("airline", "99"): {"abstain": False, "postconditions": ["exists reservations.X"]},
             ("airline", "0"): {"abstain": False, "postconditions": ["exists reservations.X"]}}
    summary, counters = gf.evaluate_specs(tmp_path, ["airline"], specs)
    assert counters["runs_total"] == 2
    assert counters["infra_error"] == 2
    assert summary["infra_error_count"] == 2
    stages = {r["stage"] for r in summary["infra_error_records"]}
    assert stages == {"task_lookup", "agent_replay"}
    assert summary["reconciliation"]["runs_scored_vs_gold_contract"] == 0
    assert summary["per_domain"]["airline"]["infra_error_count"] == 2
