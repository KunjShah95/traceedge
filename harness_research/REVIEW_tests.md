# REVIEW — Tests & Verification Quality (commits 5064c3e, 1372830)

Lens: test quality for the wave-1/wave-2 harness commits. Scope: the 11 named
test files (154 tests) plus coverage of the production code they course over.
No code or tests were edited for this review; no git mutations, no API calls.

## Method & environment

- Targeted suite: `pytest <11 files> -q` → **154 passed in 2.90s** (3 redaction-key warnings).
- Full suite: `pytest tests/ -q` → **392 passed, 9 skipped in 51.61s**. Slowest
  reviewed test: `test_gold_free_harness.py::test_incremental_cache_flush_and_resume`
  (0.85s). No timing/sleep-based tests were found in the reviewed files.
- `pytest-cov` and `coverage` are **not installed** in `.venv`
  (`--cov` → `unrecognized arguments`; `import coverage` → ModuleNotFoundError).
  Coverage below was measured with a throwaway `sys.monitoring` (PEP 669) line
  tracer run over the 11 files, counting executable lines via `dis.findlinestarts`.
  Figures are approximate line coverage (they include `__main__` guards, so they
  are slightly pessimistic) and cover **only these 11 test files**, not the
  pre-existing suite.
- Caveat: the working tree has uncommitted edits to
  `benchmark/live_repair/harness.py` and `tests/test_live_repair_harness.py`
  (the `derived_seed` `% 2**31` modulo + its range assertion). At 1372830 both
  sides were unbounded and consistent; line numbers below are working-tree lines.

### Line coverage of changed production modules by the 11 reviewed files

| Module | Coverage | Module | Coverage |
|---|---:|---|---:|
| `benchmark/harness_lib.py` | 93.9% (399/425) | `benchmark/guard_replay.py` | 94.8% |
| `src/traceedge/guard.py` | 83.0% (336/405) | `benchmark/policy_guard_replay.py` | 94.3% |
| `benchmark/runner.py` | 93.1% | `benchmark/external_runner.py` | 93.1% |
| `benchmark/external_adapter.py` | 94.1% | `benchmark/live_repair/harness.py` | 82.6% |
| `benchmark/agentdojo_contracts.py` | 65.3% (171/262) | `benchmark/live_repair/repair_runner.py` | 73.0% |
| `benchmark/gold_free_contracts.py` | 57.4% (472/822) | `benchmark/guard_bound.py` | 48.8% (178/365) |
| `benchmark/honesty_v2.py` | 42.6% (144/338) | `benchmark/adaptive_guard.py` | 41.7% (148/355) |
| `benchmark/tau2_contracts.py` | 30.9% (133/431) | `benchmark/precommit_replay.py` | 28.1% (135/480) |
| `benchmark/live_repair/run_pilot.py` | **21.6% (97/450)** | | |

Pattern: the *primitives* (harness_lib, guard, replay plumbing) are well
covered; every *entry point / sweep / pilot driver* is essentially uncovered —
exactly the code that produces the numbers in `benchmark/results/*.json`.

---

## Findings by severity

### HIGH

**H1. `run_pilot.main()` — the live pilot driver — has zero test execution.**
Only `select_tasks`/`summarize`/`PilotManifest` are imported by tests
(`tests/test_live_repair_harness.py:34`). Lines 246–574 of
`benchmark/live_repair/run_pilot.py` (21.6% file coverage) never run,
including: `--resume` integration (`run_pilot.py:366–400`, incl. the
corrupt-prior-output fallback at 395–398), the done-skip loop (464–466),
episode-cap row (467–478), spend-cap row (479–496), the
3-consecutive-errors stop (560–563), per-episode exception→infra-row dict
(534–557), `--noop-control` gating (425–445) and `--dry-run` (447–451).
`partition_resume`/`is_episode_done` are unit-tested in isolation, but nothing
tests that `main()` *uses* `done_keys`, reconstructs `spent` from kept
episodes (457), or records mismatch/retriable keys into `meta`/failure_log.
A regression that re-runs completed (paid) episodes on resume, or silently
keeps mismatched-config episodes, passes the whole suite.

**H2. The repair arm — the pilot's headline feature — is never exercised.**
`repair_runner.run_episode` is only stub-tested with `arm="control"`
(`tests/test_live_repair_harness.py:223–274`). The entire repair loop
(`repair_runner.py:400–481`: feedback construction, `agent.generate_next_message`,
tool execution, re-scoring, `repair_succeeded`) and the real-tau2 branch
(265–280, `TextRunConfig`/`build_text_orchestrator`) are untested. The repair
branch does a deferred `from tau2.data_model.message import MultiToolMessage,
UserMessage` (401) — an import-path break in a tau2 upgrade would only surface
in a paid live run. Relatedly, `_score` and `run_episode` are never tested
*composed*: `_score` is tested with fake tau2 modules (test file lines
279–326) and `run_episode` with `score_fn` stubs, so a key/shape drift between
them (e.g. `_score` returning a key `run_episode` doesn't read) is invisible.

**H3. Real sweep entry points and their infra-row machinery are untested;
only synthetic twins are.** The wave-2 claim "infra errors excluded from
denominators" is verified against fake replay functions, never against the
real ones:
- `benchmark/tau2_contracts.py:342–586` (`run()`, incl. the `_infra_record`
  helper at 406–422 and `_build_expected_state` at 314–338) — 0% covered.
  `_replay_agent_state_with_status` is tested with duck-typed envs
  (`test_contracts_harness_fixes.py:172–234`), but `_build_expected_state`
  (the other structural-failure source) has no test at all.
- `benchmark/agentdojo_contracts.py:221–272` (the real `replay_fn` backed by
  `agentdojo.functions_runtime`) — untested; `run_sweep` tests inject
  `_fake_ok_replay`/`flaky_replay` (test file lines 98–133).
- `benchmark/guard_bound.py:324–343` (`process_path`), `362–462`
  (`summarise`), `465–498` (`run`) and `benchmark/adaptive_guard.py:276–494`
  (`run`/`summarise`/`process`) — 0% covered. Notably **`workers>1` is
  untested in both** (`guard_bound.py:475–483`, `adaptive_guard.py:441`):
  the `ProcessPoolExecutor.map` path, result ordering, pickle failures of
  job tuples, and error counting (`errors[result["error"].split(":")[0]]`)
  have never executed in a test, yet the shipped 36,679-run numbers were
  produced with `--workers 8`.
- `benchmark/precommit_replay.py:326–497` (`run_tau2`), `586–688`
  (`run_agentdojo`), `272–317` (`first_diverging_call` shadow replay) — only
  pure helpers are tested (`test_precommit.py` covers 135/480 lines).
- `benchmark/honesty_v2.py:246–351` (all three raw loaders) and `371–523`
  (`build_report`/`main`) — untested; only `summarise`/`spearman` math and
  `classify_agentdojo_run` are.
- `benchmark/gold_free_contracts.py:499–609` (`evaluate_specs`, the
  gold-vs-spec agreement computation behind the paper's headline agreement
  numbers) and `998–1122` (`main`) — untested.

**H4. Provider pinning has no live-acceptance test — by construction it
cannot fail.** Tests verify the pin is *constructed* (`harness.py:184–217`
via `test_live_repair_harness.py:71–98`) and *recorded*, and
`extract_served_metadata` is unit-tested on `SimpleNamespace` messages
(lines 118–130). But no production code compares `served_provider` /
`served_model` against the pin, and no test would fail if OpenRouter/LiteLLM
silently ignored `extra_body.provider` (e.g. a litellm version that drops
unknown `extra_body` keys) and routed elsewhere: the stubbed success episode
(lines 241–256) uses `messages=[]` (empty served metadata) and still asserts
`code == "scored"`. The pin is currently an *attempt stamp*, and the suite
certifies only the stamp. Same shape in gold-free: `test_gold_free_harness.py:102–128`
verifies the pin in the outgoing body against a fake `urlopen`, which is good
request-side coverage, but a server-side ignore is undetectable offline — at
minimum a `served_provider != pin` warning/flag in `run_episode` plus a test
would close this.

**H5. Three assertions are vacuous — they pass with the feature broken.**
- `tests/test_gold_free_harness.py:220–221`:
  `assert entry["request_body"]["provider"] == {...} if "provider" in entry["request_body"] else True`.
  For the hand-made `_fake_spec` (lines 172–186) `request_body` has **no**
  `provider` key, so this asserts `True`. Deleting the pin from cached
  request bodies leaves every cache test green.
- `tests/test_replay_harness_adoption.py:41`:
  `assert manifest["input"]["contract_file_sha256"] == manifest["input"]["contract_file_sha256"]`
  — literal self-equality; the provenance hash is never compared to an
  independently computed value.
- `tests/test_gold_free.py:129–137` (`test_parse_rejects_unsafe_operator`):
  the `else` branch only raises for the `exec` case, so
  `'equals reservations.X == "a" | evil'` being *accepted* by
  `parse_postcondition` passes silently. A DSL-injection regression in the
  pipe case is invisible (and this parser guards LLM-emitted strings).

### MEDIUM

**M1. External-runner mismatch path is tested only as "raises".**
`test_external_runner_expected_count_mismatch_fails_loudly`
(`test_replay_harness_adoption.py:165–169`) asserts `ValueError` matching
`"case count mismatch"` but does not assert the expected/loaded counts appear
in the message, nor that **no manifest file is written** (the raise precedes
`_atomic_write_json`, `external_runner.py:107–112` vs 225–226 — a future
reordering that stamps a wrong-denominator manifest before raising would pass).
Also untested: the `cases=None` + `input_path` branch (`external_runner.py:99–100`,
line coverage confirms 0 hits) and the keyword-baseline `return None` branch
(line 62, claim text without "success") — the latter is the detector's
false-negative path. Per-case infra is tested only via an exploding
`claim_parser` (lines 144–162), not via evaluator/storage failure, though they
share the `except` block.

**M2. AgentDojo glob flag wiring is untested, and its `main()` cannot be
tested without polluting real results.** The inventory flag itself is tested
both ways (`test_contracts_harness_fixes.py:103–120`), but the CLI flag
`--include-injection-none` (`agentdojo_contracts.py:381–390`) and the
`include_injection_none=True` path through `run_sweep` (missed lines 286,
307–308, 323) never execute. `main()` hardcodes writes to
`benchmark/results/agentdojo_contracts{,_runs}.jsonl` (393–397) with no
`--out` parameter — unlike `guard_bound.main`/`external_runner.compare` — so
exercising it in a test would overwrite shipped results. (In the reviewed
tests themselves, all outputs correctly go to `tmp_path`; the hazard is the
untestable-by-design default.) Same pattern, lower risk:
`external_runner.py:225` default destination and `gold_free_contracts.py`
best-known `METRICS_OUT`/`SPECS_OUT` constants are never the tested path.

**M3. Fake-tau2 mocking hides signature drift.**
- `_score` fakes (`test_live_repair_harness.py:279–326`) define
  `evaluate_simulation(*, strict_replay, **kw)` with a permissive `**kw`:
  production passes six kwargs (`repair_runner.py:128–136`); a renamed/
  mistyped kwarg in production is swallowed by the fake. The two tests also
  duplicate ~20 lines of module fabrication instead of a fixture.
- `_FakeTau2Env` (`test_contracts_harness_fixes.py:172–187`) mirrors the
  assumed `set_state(..., message_history=..., strict=...)` /
  `make_tool_call(tool_name=..., requestor=...)` signatures. It faithfully
  matches current production call sites, but nothing pins those signatures to
  the real tau2 API — the mock *is* the spec. A tau2 upgrade changing
  `Message` validation (the `TypeAdapter(list[Message])` step at
  `tau2_contracts.py:362`) would pass all offline tests.
- `test_gold_free_harness.py:189–245` resume test drives `run_llm_synthesis`
  with a hand-built `_fake_spec` dict whose shape is maintained by hand
  (lines 172–186), not by calling `synthesize_llm`. If the real spec gains/
  renames a key the cache-resume logic depends on (`prompt_sha256`,
  `served_model`, `pricing_snapshot`), the fake keeps the old shape and the
  test stays green while production resume breaks.

**M4. Gold-free LLM error paths are untested.**
`synthesize_llm`'s JSON-cleanup fallback (`gold_free_contracts.py:864–865`),
HTTP/non-JSON/empty-choices responses, per-task API failure handling
(947–949: "ship heuristic for failed task"), and mid-loop budget exhaustion
after ≥1 success (only the fail-before-first-call case is tested,
`test_gold_free_harness.py:150–168`) have no tests. Corrupt/duplicate cache
lines on resume (`load_llm_cache`) are likewise untested (only missing-file,
line 335–336).

**M5. Guard: one new async branch is untested.** The sync-wrapper
awaitable-exception path (`src/traceedge/guard.py:579–581`: plain function
returning a coroutine that raises) is never hit — `test_guard_harness_fixes.py:250–268`
covers only the success case, while the equivalent callable-object and
`functools.partial` exception paths (288–301, 194–209) are covered. The
exception-observation feature therefore has a hole exactly in the
"not recognised upfront" dispatch the docstring highlights.

**M6. `harness_lib` negative/edge branches missed** (small numbers, real risk):
invalid episode `code` in `summary()` silently coerced to INFRA_ERROR
(`harness_lib.py:515–518`) — untested, and it is a *silent* coercion;
`flush()` without `output_path` (477–480); `Budget.from_dict(None)` (264);
list/tuple seed normalization (352–354); git-subprocess timeout branch
(280–281). Also `_coerce_failure_code`'s unknown-string path (132–133).

**M7. Implementation-detail and environment-brittle tests.**
- `test_derived_seed_matches_spec_formula...` (`test_live_repair_harness.py:47–49`)
  recomputes the production formula in the test. It catches one-sided drift,
  but a deliberate formula change updates both sides and passes, silently
  breaking resume identity against on-disk runs. Hardcoded golden vectors
  would fail loudly on any formula change. (Medium-low; keep a golden value
  *in addition*.)
- `test_pyproject_requires_python_capped_and_bench_extras` and
  `test_lockfile_present` (`test_gold_free_harness.py:65–87`) are config
  snapshots: exact dependency-list equality, substring pin checks, and
  `"tau2" in uv_lock_text`. They certify the pins exist as text, not that
  they resolve/install or that `extra_body` pinning works with the pinned
  litellm. Brittle to legitimate edits; valuable only as a tripwire — label
  them as such or drop the exact-list assertion (line 77).
- `test_fingerprint_contents` (`test_harness_lib.py:129–138`) asserts
  `"pydantic" in fp["packages"]` (environment-dependent) and the
  near-tautology `"tau2" not in fp["packages"] or fp["packages"]["tau2"]`
  (line 137) — passes whether tau2 is absent or present.
- `test_fingerprint_stable_and_wall_clock_independent` (117–126) compares
  two calls made microseconds apart in the same process; a
  second-resolution timestamp *value* under an innocuous key would usually
  pass. It checks key names only.
- `test_run_episode_stubbed_success...` asserts `budget.max_wall_s == 900.0`
  (line 256) — pins the default-timeout implementation constant, not behavior.
- `test_synthesize_signatures_take_no_task_dict` (283–290) checks the first
  three parameter names of `synthesize_*` but not `*args/**kwargs`, closures,
  or module globals — a `**opts` channel would pass. The *behavioral* leakage
  tests (249–280) are strong; this structural one adds little.

**M8. One confusing guard test asserts the wrong thing first.**
`test_v3_no_bound_trust_when_user_named_sources_disabled`
(`test_guard_harness_fixes.py:158–164`) asserts an *allowed* result whose own
comment admits it is allowed via the user-text path regardless of bound
trust — i.e. it passes even if v3 bound logic is deleted. The second half
(166–169) is the real test. Delete or invert the first half.
Similarly `test_guard_bound.py:177–181` (`plant_in_untrusted_with_decoy`)
first asserts on a record where the plant actually lands in the *trusted*
file (per its own comment) — only `v3` is asserted there; the meaningful
assertion is the second half (183–191).

### LOW

**L1. Test pollution / organization.**
- No `tests/conftest.py`. `test_guard_bound.py:11–13`,
  `test_guard_bound_v2fix.py:19–21`, `test_replay_harness_adoption.py:18–20`
  mutate `sys.path` at import time (persists process-wide, order-dependent)
  to compensate for the src layout — works, but masks packaging errors and
  makes isolated runs fragile. Prefer an installed/`pip install -e` layout
  or a conftest.
- Duplicated helpers across files: `_record`/`_stock_blocked`
  (`test_guard_bound.py:25–46` vs `test_guard_bound_v2fix.py:45–68`), fake DB
  classes in three files, fake-tau2-module setup twice in one file
  (`test_live_repair_harness.py:287–297`, `311–321`). A shared fixture module
  would cut drift risk (e.g. `_FakeTau2Env` semantics diverging per file).
- Naming is by wave, not by module under test: `test_guard_bound_v2fix.py`,
  `test_guard_harness_fixes.py`, `test_contracts_harness_fixes.py`,
  `test_replay_harness_adoption.py`, `test_gold_free_harness.py` (vs
  `test_gold_free.py`). Finding "which tests cover `tau2_contracts.run`"
  requires grepping all of them. Acceptable for wave work; consider renaming
  as the suites stabilize.
- `test_simulated_fault_is_runtime_error_subclass`
  (`test_replay_harness_adoption.py:80–83`) is a trivially-true hierarchy
  check; the behavioral swallowing is already covered at lines 48–77.
- Positives on hygiene: fake `sys.modules` entries are installed via
  `monkeypatch.setitem` (auto-undone); every reviewed test writes only under
  `tmp_path`; `run_smoke_demo()` is called without a path and writes nothing
  (`harness_lib.py:630–631`). No test in scope writes to real
  `benchmark/results/` paths. No flaky timing: no sleeps, no wall-clock
  assertions beyond presence of `wall_s` keys.

---

## Coverage gaps — actionable table

| # | Path (why untested → risk → suggested test) |
|---|---|
| G1 | `benchmark/live_repair/run_pilot.py:366–400` resume branch of `main()` → paid episodes re-run or mismatched-config episodes silently kept → drive `main()` with stubbed tau2 (`sys.modules` fakes like existing `_score` tests), pre-seeded output JSON with matching/mismatched/infra episodes; assert kept `done`, `meta.resume` counts, and that stub `run_episode` is not called for done keys. |
| G2 | `run_pilot.py:425–451` noop-control & dry-run gating → a broken noop path reports pilot success → `--noop-control` with a stub task whose gold diff is empty must return 2 and write `noop-control-failed`; `--dry-run` must write 0 episodes and make 0 `run_episode` calls. |
| G3 | `run_pilot.py:467–496, 534–563` episode/spend caps, exception→infra row, 3-error stop → runaway spend or infinite error loop in live runs → stub `run_episode` raising/costing; assert cap rows appended once, loop breaks, status strings. |
| G4 | `repair_runner.py:400–481` repair arm + 265–280 real orchestrator construction → headline repair feature broken only discovered live → stub orchestrator exposing `agent.generate_next_message`, fake `MultiToolMessage`/`UserMessage` modules; assert feedback sent, tool results applied, `repair_succeeded` flips, re-score called. |
| G5 | Provider-pin live acceptance (`harness.py:184–246`, `repair_runner.py:394–397`) → pin ignored by provider, results silently unpinned → add production check: if `served_providers` non-empty and disjoint from pin `only`, stamp `provider_pin_mismatch=True` (and/or infra-code); test with stub messages serving a different provider. |
| G6 | `benchmark/tau2_contracts.py:314–338, 342–586` (`_build_expected_state`, `run`, `_infra_record`) → infra rows in the shipped tau2 numbers never produced by tested code → build a 2-file tmp results dir + fake `get_environment` factory; assert expected-state failure yields `code=infra_error` record and denominator excludes it. |
| G7 | `benchmark/agentdojo_contracts.py:221–272` real replay fn; `:378–405` CLI flag → real-sweep infra rows / `--include-injection-none` wiring untested → stub `agentdojo` modules in `sys.modules`, run `main()` with monkeypatched `ROOT`-results path (or add `--out`); assert flag flips inventory counts in written summary. |
| G8 | `benchmark/guard_bound.py:465–498` + `adaptive_guard.py:431–468` `workers>1` → the shipped runs used 8 workers; ordering/pickle/error-count bugs invisible → tmp corpus of ~6 records (reuse `_tiny_agentdojo_tree`), assert `run(..., workers=2)` summary equals `workers=1` summary (modulo timing), incl. one corrupt file counted in `errors`. |
| G9 | `benchmark/external_runner.py:99–100, 62, 107–112` → file-input path, no-claim path, mismatch-before-write untested → `compare(cases=None, input_path=tmp)`; claim without "success" → `benchmark_success` agreement path; mismatch → assert output file does **not** exist and message contains both counts. Replace vacuous asserts H5 (`test_replay_harness_adoption.py:41` with independently computed hash; `test_gold_free_harness.py:220–221` with unconditional assert on a spec that has the pin; `test_gold_free.py:129–137` with `pytest.raises` for both bad strings). |
| H10 | `benchmark/gold_free_contracts.py:847–865, 947–949, 912–980` LLM error & mid-loop budget paths → silent heuristic fallback / overspend untested → fake `urlopen` returning non-JSON and raising `HTTPError`; `synthesize_fn` failing on task 2 of 3 → failures dict + heuristic spec shipped; budget exhausting after 1 success → `stopped` set, 1 cache line. |
| H11 | `benchmark/honesty_v2.py:246–351` loaders → pooled 44k-run numbers built by untested parsers → tiny tmp JSON trees per loader (tau2/tau-bench/agentdojo shapes), incl. one infra-coded and one `success=None` row; assert skip rules (337–351). |
| H12 | `benchmark/precommit_replay.py:272–317, 326–497, 586–688` shadow replay & sweep drivers → 73.4% catchable claim rests on untested drivers → fake env factory with scripted `make_tool_call` mutations; assert `first_diverging_call` index/tool and that replay errors increment counters without aborting. |
| H13 | `src/traceedge/guard.py:579–581` sync-fn-returning-coroutine exception → error-text identifiers unobserved in that dispatch → sync fn returning a coroutine that raises with an attacker IBAN; assert tool observation + reraised exception (mirror lines 288–301 test). |
| H14 | `benchmark/harness_lib.py:515–518, 477–480, 264, 352–354` silent code coercion etc. → corrupt episode code silently becomes infra (or crashes, untested) → `record_episode(code="bogus")` → summary counts it infra; `flush()` with no path → `ValueError`; `Budget.from_dict(None)`; list-seed normalization. |
| H15 | `benchmark/live_repair/harness.py:194–196` malformed openrouter model (`openrouter/foo`, no vendor) returns attempted-but-empty pin; `:114–118` `episode_code` legacy fallbacks; `:274–293` `budget_dict_for_episode`/`sha256_file` → partially-mocked pin shapes (`build_llm_args` drops them via `pin.get("order")`, harness.py:215 — untested interplay) → empty-pin model through `build_llm_args` asserts no `extra_body`; `episode_code({"error": "x"})` → INFRA; missing file → `sha256_file is None`. |

---

## Mutation spot-checks (mental)

| Mutation | Would the suite fail? | Verdict |
|---|---|---|
| Make `denominator_eligible(INFRA_ERROR)` return `True` (`harness_lib.py`) | Yes — `test_harness_lib.py:36–48`, `:208–227`, external-runner infra test (`test_replay_harness_adoption.py:144–162`), `summarize` test all assert exclusion with numbers | **Strong** |
| Revert guard_bound v2 corroboration to single-hit blocks (`guard_bound.py` ReplayGuards) | Yes — `test_guard_bound_v2fix.py:85–104` asserts real-guard equivalence (`False`) for money/date/id single hits, checked three ways (direct, record, stock replay) | **Strong** |
| Remove `extra_body.provider` pin from `build_llm_args` | Yes — `test_live_repair_harness.py:71–85`, factory assert at :220, identity asserts :237 | **Strong (request side only; see H4)** |
| Delete expected-count check (`external_runner.py:107–112`) | Yes — `:165–169` raises-expectation fails | **Strong for raise; weak for no-write/counts (M1)** |
| Remove provider pin from *cached* gold-free request bodies | **No** — vacuous conditional assert `test_gold_free_harness.py:220–221` | **Weak (H5)** |
| Make `parse_postcondition` accept `\|` injection | **No** — `test_gold_free.py:129–137` silently passes the pipe case | **Weak (H5)** |
| Make `run_pilot.main` ignore `done_keys` (re-run done episodes) | **No** — `main()` never executes in tests; `partition_resume` unit test still passes | **Absent (H1)** |
| Change `derived_seed` separator `"|"` → `":"` in production only | Yes — test recomputes with `"|"` (`test_live_repair_harness.py:48`) | OK one-sided; golden vectors preferred (M7) |

## Verified strengths (keep)

1. **Guard equivalence tests are exemplary.** `test_guard_bound_v2fix.py`
   checks the fast ReplayGuards against the *real* `WriteGuard` three ways
   (direct objects, full-record replay, stock `guard_replay.replay`) with
   identical observations, covering money/date/id corroboration thresholds,
   high-risk tools, destination kinds, and trusted-value exclusion — and
   asserts v1/v3 semantics *differ* where they should (lines 91–92, 142–143).
   This is the pattern the rest of the suite should copy.
2. **Atomicity tests assert the real invariant**: crash during `os.replace`
   (monkeypatched) leaves the previous file byte-identical and no temp files
   (`test_harness_lib.py:252–270`, `test_live_repair_harness.py:403–415`).
3. **Denominator discipline is tested end-to-end at multiple layers**:
   primitive (`denominator_eligible`), manifest summary, `runner.py` metrics,
   `external_runner` metrics, pilot `summarize` — infra rows never inflate a
   denominator in any of them.
4. **Leakage tests are behavioral, not structural**: mutating gold fields and
   asserting identical synthesis output (`test_gold_free.py:83–97`), sentinel
   values absent from the captured LLM prompt (`test_gold_free_harness.py:249–280`).
5. **Resume/budget tests use exploding stubs for the negative claim**:
   resume must not call synthesize (`:225–236`); budget reserve must prevent
   any call (`:150–168`). These fail if the feature is removed, not just if
   it changes.
6. **Corrupt-input handling**: unparsable AgentDojo JSON becomes an infra row
   with domain recovered from path (`test_contracts_harness_fixes.py:123–165`);
   duplicate case IDs fail loudly in two independent layers (103–101, 172–177).
7. **Determinism/hygiene**: no network, no API keys, no sleeps, all file
   outputs under `tmp_path`, monkeypatched `sys.modules` properly scoped;
   reviewed files run in 2.9s and are order-independent in practice.

## Bottom line

The wave-1/2 *primitives* (harness_lib, guard v3, ReplayGuards equivalence,
denominator exclusion, cache resume) are genuinely well tested — several
tests here would catch exactly the regressions they were written for. The
verification debt is concentrated where the money is spent: **the drivers**
(`run_pilot.main`, the real tau2/AgentDojo sweep functions, `guard_bound.run`
with workers>1, gold-free `evaluate_specs`, honesty loaders) run only in
production, and the provider pin is certified as a stamp rather than as
accepted routing. Fix H5's three vacuous asserts first (minutes), then add
one stubbed-`main()` pilot test (G1–G3) and one `workers=2` equivalence test
(G8); those three additions would close the largest gap between "tests pass"
and "the shipped numbers are reproducible by tested code".
