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
    assert gf.precall_reserve_usd(prompt, 400, None) == 0.0
    assert gf.budget_stop_reason(0.0, 0.1, 1.0) is None
    stop = gf.budget_stop_reason(0.95, 0.1, 1.0)
    assert stop is not None and stop.startswith(gf.BUDGET_EXCEEDED)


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
        "request_body": {"model": MODEL, "messages": [{"role": "user", "content": prompt}]},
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
        assert entry["request_body"]["provider"] == {"order": ["Google"], "allow_fallbacks": False} \
            if "provider" in entry["request_body"] else True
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
