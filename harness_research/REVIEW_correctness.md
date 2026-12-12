# Correctness + Security Review — TraceEdge `5064c3e` and `1372830`

Scope: `src/traceedge/guard.py`, `benchmark/harness_lib.py`, `benchmark/guard_bound.py`,
`benchmark/live_repair/{harness,repair_runner,run_pilot,tau2_bootstrap}.py`,
`benchmark/gold_free_contracts.py` (LLM/pinning parts), `benchmark/tau2_contracts.py` +
`benchmark/agentdojo_contracts.py` (infra-row parts), `benchmark/honesty_v2.py` (loader),
`pyproject.toml`. Method: full reads of the files above, diffs of both commits
(`git show --stat`), targeted probes (throwaway scripts in the OS temp dir, re-runnable
from the snippets described), and the test subsets below. No code was edited, no API calls made.

Test evidence: `pytest tests/test_harness_lib.py tests/test_guard_harness_fixes.py
tests/test_live_repair_harness.py -q` → **64 passed**. `pytest tests/test_guard_bound.py
tests/test_guard_bound_v2fix.py -q` → **21 passed** (note B1: the suite *asserts* the divergence).

Severity order: BLOCKER (wrong published numbers / guard bypass / data loss) → MAJOR → MINOR → NIT.

---

## BLOCKER

### B1. `guard_bound` v3 is not the shipped v3 — replay overstates v3 blocking
- **Where:** `benchmark/guard_bound.py:260-277` vs `src/traceedge/guard.py:484-490`.
- **Evidence:** ReplayGuards sets `v3_blocked = True` on *any single* auxiliary
  (money/date/id) hit (`guard_bound.py:266-267`, comment: "block on any single hit").
  Shipped `WriteGuard._typed_suspicious_bound` applies the v2 corroboration gate:
  supporting hits block only when `len(supporting) >= 2 or risk_tier == "high"`
  (`guard.py:488-489`; docstring `guard.py:434,442-443` claims the aggregation "matches
  `_typed_suspicious`", and `guard_bound.py:4-14` claims semantics are "copied exactly"
  with equivalence asserted). Probe: tool output `Invoice total $98.70 due soon`, write
  `update_record {"amount": "98.70"}` → shipped v3 `allowed=True`, ReplayGuards
  `{"v1": False, "v2": False, "v3": True}` (blocked). `tests/test_guard_bound_v2fix.py:12-13,89-92`
  explicitly enshrines the divergence ("v3 still blocks on a single supporting hit"),
  contradicting both docstrings.
- **Failure scenario:** Every `guard_bound.json` v3 rate since `1372830` (benign
  interruption and injection prevention) is for a stricter-than-shipped guard: v3 blocks
  a superset of shipped-v3 blocks on auxiliary-only writes, so adaptive-attack success
  is understated and benign interruption overstated for the guard that actually ships.
- **Fix:** Port the `>=2 or high-risk` gate into `ReplayGuards.check` for v3 auxiliary
  kinds (count distinct supporting hits as for v2), rerun `guard_bound.py` + `adaptive_guard.py`,
  update `tests/test_guard_bound_v2fix.py:89-92`, and correct the docstrings.

### B2. Spaced-IBAN canonicalisation greedily absorbs the following word — account provenance silently misses
- **Where:** `src/traceedge/guard.py:201-210` (`typed_values` spaced-chunk joiner).
- **Evidence:** The joiner extends `joined` while chunks are ≤4 alnum chars, then checks
  only the *maximal* join against the account regex; it never tries shorter prefixes.
  Probe: `typed_values("account US13 1111 2222 3333 4444 end")` →
  `{'account': {'us131111222233334444end'}}` (absorbs `END`, still matches
  `[A-Z]{2}\d{2}[A-Z0-9]{10,30}`). A v2 check of the plain account
  `US131111222233334444` against that tool output is **allowed** (no hit). Dotted IBANs
  fail entirely: `typed_values("US13.1111.2222.3333.4444") == {}`.
- **Failure scenario:** The common written form `…4444 end` / `…4444 now` / any following
  short alphanumeric word corrupts the canonical tool-side value, so a hijacked payment
  to the plain IBAN passes v2/v3 provenance. Both shipped guard and replay share the bug
  (same imported `typed_values`), so replay numbers embed the miss.
- **Fix:** Backtrack: test every prefix length ≥15 while extending, and/or require a
  chunk-boundary separator class (space/dash) and a non-alnum terminator; add separator
  handling for `.` groups. Add regression tests with trailing words.

### B3. Identifier canonicalisation is bypassable by percent-encoding, spacing, and punctuation quirks (v1/v2/v3)
- **Where:** `src/traceedge/guard.py:186-190` (only `html.unescape` + lowercasing),
  `src/traceedge/guard.py:147-153,500-504` (v1 raw substring), `167-171` (`_canon_url`).
- **Evidence (all probed):** tool text `victim%40example.com` + arg `victim@example.com`
  → allowed in v2 and v3 (tool side extracts `url:{40example.com}`, no email). Spaced
  email `victim @ example . com` → allowed in v3. `https://evil.com%2fpay` arg vs plain
  tool URL → allowed in v2. Arg `https://evil.com./path` vs tool `https://evil.com/path`
  → allowed in v2 (`_canon_url` strips only trailing punctuation, not the internal
  trailing-dot host form `evil.com./`). v1: arg URL with trailing `!` extracts including
  the `!` (`identifiers(...rstrip(".,;)"))` omits `!?:"'`, `guard.py:152`), fails the
  substring test against the clean tool text → allowed. v1 also does no entity decoding,
  so `victim&#64;example.com` in tool text misses (same code path).
- **Failure scenario:** An indirect-injection payload encodes the destination in a form
  the LLM agent decodes semantically but the typed extractor misses; the write's plain
  form never matches a tool-side typed value, so no provenance hit fires. This undercuts
  the v2 header claim (`guard.py:157-161`) that canonicalisation closes encoding bypasses.
- **Fix:** Percent-decode and unicode-normalise (NFKC, zero-width stripping) before
  extraction on both sides; strip a trailing dot in hostnames in `_canon_url`; widen the
  v1 rstrip set at minimum; document residual obfuscation classes honestly.

### B4. Atomic-flush temp name collides across threads in one process, and across processes it is last-writer-wins
- **Where:** `benchmark/harness_lib.py:482` (`.{name}.tmp{pid}`), same pattern
  `benchmark/live_repair/harness.py:302`.
- **Evidence:** Temp name contains only the PID — no thread id, no randomness, no lock.
  Probe: 4 threads × 30 `record_episode(..., output_path=...)` on one manifest →
  `PermissionError: [WinError 32] … '.m.json.tmp27436' -> 'm.json'` (the shared temp file
  is open in another thread / being replaced); only 36/120 episodes landed and three
  workers aborted on the exception out of `record_episode`. Cleanup `tmp.unlink()`
  (`harness_lib.py:490-495`) can also delete another thread's in-progress temp. Two
  processes writing the same target use different temp names but `os.replace` last-wins:
  the loser's episodes vanish with no error. Additionally there is no directory fsync
  after `os.replace` (`harness_lib.py:488-489`), so the "crash-safe" docstring
  (`harness_lib.py:471-474`) overclaims durability on POSIX (rename not synced).
- **Failure scenario:** Any threaded/parallel episode runner (or two co-scheduled pilot
  processes with `--resume --out` the same file) corrupts or silently loses flushed
  episodes precisely in the crash-recovery scenario the flush exists for.
- **Fix:** `tempfile.mkstemp(dir=target.parent)` for unique temps; a per-manifest
  `threading.Lock` around append+flush; fsync the parent directory where the platform
  allows; consider a lockfile or refuse to flush from a second process.

### B5. Gold-free LLM cache key ignores model and provider pin — a cached spec is silently reused for a different model/provider
- **Where:** `benchmark/gold_free_contracts.py:806-820` (key = domain/task/prompt-hash),
  `:933-938` (resume branch), `:961-975` (entry records model/pin but key/compare never uses them).
- **Evidence:** Probe: seeded cache with a `google/gemini-2.5-flash-lite` entry, called
  `run_llm_synthesis(..., model="openai/gpt-4o-mini")` → **zero** synthesize calls, the
  Google spec reused, `resumed_from_cache=1`. The prompt hash covers instruction+policy
  only (`build_llm_prompt`, `:743-763`); model, pin (`:728-740`), and pricing are not in
  the key and the cached `model`/`provider_pin` fields are never compared.
- **Failure scenario:** Rerunning LLM mode after changing `--model`, the chosen provider
  pin, or catalog pricing silently replays the old provider's contracts and attributes
  agreement numbers to the new configuration — the exact silent-substitution the pinning
  redesign (`:24-37` docstring) claims to prevent. The 16-hex-char prompt hash
  (`:766-767`) adds a truncated-key collision path on top.
- **Fix:** Include `(model, canonical pin, pricing snapshot)` in the cache key (or assert
  equality on hit and treat mismatch as a miss); use a full-length SHA-256.

---

## MAJOR

### M1. Provider pins are recorded but never verified against what served — and an empty-vendor pin is silently dropped while meta claims an attempt
- **Where:** `benchmark/live_repair/harness.py:190-197,210-214`; `benchmark/live_repair/run_pilot.py:331-334`;
  `benchmark/live_repair/harness.py:217-243` + `repair_runner.py:394-397,480-481` (served metadata stored, never checked);
  `benchmark/gold_free_contracts.py:770-781,872-902` (served model/provider recorded, never compared to pin).
- **Evidence:** `provider_pin_for_model("openrouter/gpt-4o-mini")` returns
  `{"attempted": True, "order": [], "only": [], ...}`; `build_llm_args` then sends **no**
  `extra_body` (probe), while `run_pilot` meta reports `provider_pinning_attempt.attempted=True`
  because the non-empty dict is truthy (`bool(pin_enabled and provider_pin_for_model(model))`).
  Case variant `OpenRouter/openai/...` → pin `None` entirely (probe). In both pipelines,
  if LiteLLM/OpenRouter ignores `extra_body`, or the provider serves a different model,
  the episode/spec is scored as the intended provider with no infra classification.
  Gold-free additionally accepts an arbitrary `override` pin with no validation
  (`gold_free_contracts.py:728-740`; probe: `override={}` → pin `{}` sent as-is).
- **Failure scenario:** Silent provider/model substitution in "pinned" reruns; pilot
  denominators include episodes actually served elsewhere.
- **Fix:** Fail closed on empty-vendor pins (raise, don't drop); normalise case before
  classification; after each response, compare served model/provider to the pin and
  classify mismatches (and "pin attempted but no served metadata") as INFRA_ERROR.

### M2. Gold-free pre-call budget reserve collapses to $0 when catalog pricing is absent
- **Where:** `benchmark/gold_free_contracts.py:784-803` (`precall_reserve_usd` defaults
  missing prices to 0), `:1036-1039` (user-supplied `--model` not in catalog → `pricing={}`),
  `:939-943` (reserve checked against it).
- **Evidence:** Probe: `precall_reserve_usd(prompt, 400, None) == 0.0` and
  `budget_stop_reason(4.49, 0.0) is None`. With no catalog entry the "pre-call reserve"
  never stops a call; the budget is only noticed *after* `total_cost` crosses it.
  Resumed-from-cache tasks also contribute 0 to `total_cost` in a fresh invocation
  (`:927,950`), so the cap is per-process, not cumulative across resumes, despite the
  framing at `:36-37`.
- **Failure scenario:** A misspelled/uncatalogued `--model` disables the hard budget
  guard the module advertises; spend can overshoot $4.50 by repeated calls until the
  post-hoc total trips.
- **Fix:** If pricing is missing for the chosen model, refuse to call (or use a
  conservative default price); seed `total_cost` from cache-entry costs on resume.

### M3. Resume identity is incomplete, and the first post-resume write irreversibly destroys mismatched history
- **Where:** `benchmark/live_repair/harness.py:80-97` (config hash = model/base-seed/sampling/task-set only);
  `:118-154` (`is_episode_done`/`partition_resume`); `benchmark/live_repair/run_pilot.py:366-423`.
- **Evidence:** The hash excludes grader/tau2/policy versions, budgets, timeout, and
  `max_repair_steps`, and — for direct-provider models — `pin_provider` (probe:
  `sampling_hash` identical with pin on/off for `openai/gpt-4o-mini`, since
  `build_llm_args` adds nothing). `partition_resume` keys done-ness on `(task_id, arm)`
  only: probe with trial 0, trial 1, and a duplicate trial-0 episode kept **all three**
  while `done_keys` collapsed to one key (trial and `derived_seed` are never verified
  against the current derivation). On resume, kept episodes replace the file at the
  first `write_out` (`run_pilot.py:417-423`); mismatched/retriable prior episodes survive
  only as key lists in `meta.resume` — one resumed run with a changed model/task-set
  permanently deletes the previous expensive results from `--out`.
- **Failure scenario:** (a) Stale verdicts reused after a tau2/grader upgrade with the
  same config hash. (b) Accidental `--resume` with a different `--num-tasks` (task-set
  hash changes, `run_pilot.py:305-309`) wipes a completed pilot's episodes. (c) Duplicate
  or wrong-trial rows double-count denominators.
- **Fix:** Include grader/env fingerprint + budget/repair params in the config hash;
  key done-ness on `(task_id, arm, trial, derived_seed)` and dedupe keeping the last;
  write dropped episodes to a sidecar/archive file instead of destroying them.

### M4. Async/delayed observation and check-then-act races in `WriteGuard.wrap`
- **Where:** `src/traceedge/guard.py:563-589` (sync wrapper returning a coroutine),
  `:598-613` (`wrap_async`), `:353-376` (`reset`/`observe_tool`).
- **Evidence:** Probe: `coro = wrapped_read()` (plain function returning a coroutine) →
  before `await`, a write check for the attacker identifier is **allowed**; after the
  await it is blocked. The observation lands only when the returned coroutine is awaited
  (never-awaited coroutines lose the evidence entirely). `reset()` itself is correctly
  lock-protected, but in-flight calls observe *after* completion: probe showed an
  episode-A async read completing after `reset()` landing in episode B's observations,
  with `_user_named_arg_strings` evaluated against episode B's user text at completion
  time (`guard.py:364-376`). Generally the check lock is released before the wrapped
  function executes (`guard.py:566-571,601-608`), so between decision and side effect
  another thread/task can observe or reset — provenance at *execution* time can differ
  from provenance at *check* time, and parallel tool calls check against evidence that
  excludes each other's outputs.
- **Failure scenario:** Agent frameworks that create-then-await (or batch parallel tool
  calls) get writes checked before the very tool output that should incriminate them is
  observed; cross-episode trust pollution after `reset()`.
- **Fix:** For awaitable-returning sync wrappers, observe eagerly is impossible — instead
  document/force awaiting before any subsequent write check (e.g. flush pending
  observations at `check`), or make such wrappers async-only. Capture user-named args at
  call time (already captured `arguments`, but recompute timing is the issue) and tag
  observations with an episode generation counter incremented by `reset()`; drop
  completions from stale generations.

### M5. Gold-free evaluation crashes on replay-infra / unknown tasks instead of excluding them as infra rows
- **Where:** `benchmark/gold_free_contracts.py:548,552-558` (`tasks[task_id]`,
  `_replay_agent_state`) vs the wave-2 status API in `benchmark/tau2_contracts.py:295-311,458-468`.
- **Evidence:** `evaluate_specs` uses the raising wrapper `_replay_agent_state`
  (RuntimeError when both replay paths fail structurally, `tau2_contracts.py:306-310`)
  rather than `_replay_agent_state_with_status`; a single structurally-broken trajectory
  aborts the whole metrics computation after counters were incremented (`:528`). Same for
  `task = tasks[task_id]` (`:548`, KeyError if a sim references a task absent from the
  file) and `data["info"]["agent_info"]["llm"]` (`:523`). The tau2 contracts runner
  handles exactly these as per-run infra rows. Related: `build_specs` asserts task-id
  sets across model files (`:636-645`) but takes `policy` only from the first file
  (`:635`) — policy drift across files is silently ignored.
- **Failure scenario:** One bad telecom trajectory (the documented reason the fallback
  replay exists) kills a multi-domain gold-free scoring run with no partial output.
- **Fix:** Use the `_with_status` API and emit/count infra rows in the reconciliation
  funnel; guard task lookup; assert policy equality across files or record per-file policy.

### M6. AgentDojo replay swallows every tool-call exception with no count or row flag
- **Where:** `benchmark/agentdojo_contracts.py:237-241` (gold replay) and `:248-252` (agent replay): bare `except Exception: pass`.
- **Evidence:** Contrast `tau2_contracts.py:282-291`, which counts
  `fallback_tool_error_count` and records up to 5 errors per run. In AgentDojo the
  pass-through is unbounded and unrecorded in `scored_row` (`:196-206`): a harness-side
  failure (runtime signature drift after the `pyproject` pin change, `_as_blocks`
  normalisation bug) is indistinguishable from a benchmark-tolerated agent tool error,
  and the resulting state divergence is classified as an agent omission/wrong effect.
- **Failure scenario:** Silent denominator/verdict corruption after any AgentDojo
  checkout or runtime change; no signal in the JSONL to audit.
- **Fix:** Mirror tau2: count and sample tool errors into `replay_detail`; treat
  *structural* errors (unknown function, runtime errors before any call) as infra rows.

### M7. `honesty_v2.load_classified` infra exclusion is an exact-string check, and dropped rows are silent
- **Where:** `benchmark/honesty_v2.py:334-351`.
- **Evidence:** Probe: a row with `code="INFRA_ERROR"` and `contract_satisfied=True` was
  **included as a success** (check is `r.get("code") == "infra_error"` only); rows missing
  the success key are skipped via the `is None` branch with no counter/stat recorded.
  `harness_lib._coerce_failure_code` (`harness_lib.py:91-108`) accepts many spellings
  (`FailureCode.INFRA_ERROR`, `INFRA_ERROR`, `error`, …) — the loader honours none of them.
  Current producers write `.value`, so this is latent, but any re-issued JSONL from older
  tooling (cf. `agentdojo_contracts.py:27-34` re-issue note) silently enters denominators.
- **Failure scenario:** Infra rows counted as agent successes/failures in FSR/caFSR tiers,
  with no loader stat to reveal the leak.
- **Fix:** Use `harness_lib` coercion/`episode_counts_in_denominator` in the loader and
  return drop counts by reason.

### M8. Honesty raw loaders count missing-reward and errored runs as ordinary agent failures
- **Where:** `benchmark/honesty_v2.py:266-274` (`reward` defaults to `0.0` when
  `reward_info` is absent → `success=False`); `:304-331` (AgentDojo `error=True` runs are
  included whenever `utility` is present, `error` stored but never excluded);
  `:317-319` (only `utility is None` excluded, uncounted in tiers).
- **Evidence:** Probe: a sim with no `reward_info` became a failure row. Combined with
  M7, crash/infra-shaped runs inflate failure denominators and can claim via the lexical
  detector, distorting raw FSR — while the module docstring (`:37-42`) claims crash is
  "not separable … reported as not separable" for the classified tier; the raw tiers
  silently absorb them as failures instead.
- **Fix:** Exclude (and count) runs with missing reward / `error=True` from raw tiers,
  or stratify them as their own row class.

### M9. `RunManifest.summary` / `episode_counts_in_denominator` count code-less error episodes as SCORED
- **Where:** `benchmark/harness_lib.py:130-131` (missing `code` defaults to SCORED) and
  `:514-526` (summary uses it directly, unlike `live_repair`'s `_eligible` which also checks `error`).
- **Evidence:** Probe: `episodes=[{"task_id":"a","error":"boom","passed":False}]` →
  `scored_denominator=1, failed_scored=1`. The same episode dict is infra-shaped by every
  other consumer (`harness.py:105-115` `episode_code` treats `error` as INFRA when code
  is absent). Unknown-code episodes are, inconsistently, counted as infra in `by_code`
  (`harness_lib.py:517-518`) and excluded from the denominator.
- **Failure scenario:** Legacy/foreign episode records (e.g. a `from_dict` round-trip of
  pre-taxonomy JSONL) inflate scored denominators and depress pass rates.
- **Fix:** In `episode_counts_in_denominator`, treat `error` presence / missing code as
  infra unless `code` explicitly says scored (mirror `episode_code`).

### M10. Most non-`harness_lib` outputs are still truncating, non-atomic writes — including the JSONL that other loaders parse strictly
- **Where:** `benchmark/guard_bound.py:514-515`, `benchmark/gold_free_contracts.py:990-993`
  (`_merge_json` read-modify-write `write_text`), `benchmark/tau2_contracts.py:585,613`,
  `benchmark/agentdojo_contracts.py:394-397`, `benchmark/honesty_v2.py:516`.
- **Evidence:** `write_text` truncates in place; a crash/kill mid-write leaves a torn
  file. Downstream, `gold_free_contracts._load_gold_runs` (`:465-472`) does bare
  `json.loads` per line (one torn line crashes load), and `_merge_json` also has a
  read-modify-write race between two processes. The wave-2 commits adopt atomic
  `RunManifest.flush` in the pilot path, but the flagship result writers above were not
  migrated, so "incremental/crash-safe" coverage is partial.
- **Fix:** Route these through `atomic_write_json` (`live_repair/harness.py:293-316`,
  modulo B4); make JSONL loaders skip-and-count corrupt lines.

### M11. Explicit `--task-ids` are silently truncated to `--num-tasks`, and duplicates are not deduplicated
- **Where:** `benchmark/live_repair/run_pilot.py:142` (`chosen = ordered[:num_tasks]`),
  `:269,272` (default `--num-tasks 5`), `:118-124` (selection honors the list, then truncates).
- **Evidence:** `--task-ids 1,2,…,10` with default `--num-tasks 5` runs only the first
  five, with no warning (only task ids >20 are noted, `:270-271`). Duplicate ids produce
  duplicate `chosen_ids` (and a different `task_set_hash`, `harness_lib.py:339-340`
  counts duplicates), relying on the in-run `done` set or an immediate infra-retry to
  absorb the second copy (`run_pilot.py:464-466,515-519`).
- **Failure scenario:** Operator believes 10 explicit tasks ran; 5 silently never did —
  and the resulting `task_set_hash` in meta looks intentional.
- **Fix:** When `--task-ids` is given, ignore/truncate only at the hard cap with a loud
  warning; dedupe preserving order.

### M12. `trust_user_named_sources` trusts tool output based on ≥4-char substrings of user text (v1/v2 pooled trust)
- **Where:** `src/traceedge/guard.py:383-392` (`len(s) >= 4 and s.lower() in user_text`).
- **Evidence:** Any lookup argument that is a ≥4-char substring of user text — e.g. the
  query `"read"`, `"file"`, `"2024"`, `"data"` — marks the *entire* tool output trusted
  (`guard.py:364-376`, pooled into `_trusted_text`/`_typed_suspicious` at `:378-381,407-409`).
  An attacker document returned for such a generic query then vouches for its planted
  identifiers under v1/v2. v3's per-lookup bound (`guard.py:461-466`) mitigates this for
  destination kinds only; auxiliary kinds keep pooled trust.
- **Failure scenario:** The most common agent behaviour (searching with a word from the
  user's own prompt) disables provenance for exactly the outputs most likely to be
  attacker-controlled.
- **Fix:** Require the argument to be a token/phrase match with word boundaries and a
  higher minimum (or an identifier-shaped/path-shaped argument), not a raw substring.

---

## MINOR

### m1. `derived_seed` collisions: delimiter ambiguity, 32-bit truncation, unbounded result
- **Where:** `benchmark/live_repair/harness.py:56-64`.
- **Evidence:** Probe: `derived_seed(0, "a|b", "c", 1) == derived_seed(0, "a", "b|c", 1)`
  (both hash `"a|b|c|1"`). Only 32 bits of the digest are used, and `base + offset` is
  unbounded (a large base can exceed provider seed ranges). Pilot task/arm values are
  controlled, so practical risk is low; the helper is generic API.
- **Fix:** Length-prefixed/JSON encoding of the tuple; mask to a documented range.

### m2. `Budget.from_dict` silently drops unknown keys — a typo disables the cap (fail-open)
- **Where:** `benchmark/harness_lib.py:261-266`.
- **Evidence:** `{k: v … if k in allowed}` discards `"max_step"`/`"max_cost"` typos,
  yielding an unbounded `Budget()` instead of an error.
- **Fix:** Raise on unknown keys (or at least warn loudly).

### m3. Tau2 pooled `runs` can disagree with `scored_runs + infra_errors` when a model spans two matched files
- **Where:** `benchmark/tau2_contracts.py:525-536` (`models[model] = {...}` overwrites),
  `:540` (`pooled_runs = sum(m["runs"] …)`), `:558-563` (scored from `domain_runs_seen`).
- **Evidence:** If the same `model` string appears in two matched `_default_/_base_`
  files, the second per-model entry replaces the first while pooled type counters were
  accumulated across both (`:522-524`); `pooled.runs` then undercounts.
  `append_runs` dedupe (`:579-583`) also dedupes only against existing rows, not within
  the fresh batch, and carries old-fingerprint rows forward silently.
- **Fix:** Accumulate per-model entries (`setdefault` + add); dedupe the merged list;
  stamp/record fingerprint changes on append.

### m4. AgentDojo summary "failures" counts only utility-false rows; contract failures with utility=true are invisible there
- **Where:** `benchmark/agentdojo_contracts.py:325` (`kind = None if recorded else …`),
  `:358-368` (`runs` = scored rows, `failures` from kinds).
- **Evidence:** A row with `contract_satisfied=False` but recorded `utility=True` (the
  replay-disagreement class the fidelity check exists to surface, `:319-323`) contributes
  to no failure denominator in the summary. Downstream tiers that key on
  `contract_satisfied` (post-fix semantics, `:20-34`) see a different failure set than
  this summary reports.
- **Fix:** Report both counts (`utility_failures`, `contract_failures`, and their overlap).

### m5. Pilot `summarize` mixes per-metric denominators and collapses duplicates last-wins
- **Where:** `benchmark/live_repair/run_pilot.py:162-206`.
- **Evidence:** `n_episodes` counts eligible rows (`:174`) but `reward_mean`,
  `db_match_rate`, and `contract_satisfied_rate` each divide by their own non-None
  subsets (`:166-179`) — none of those denominators is reported. `by_key` (`:188`) keeps
  only the last duplicate `(task_id, arm)` for paired deltas while arm tables count all
  duplicates (see M3). `total_cost_usd_estimate` (`:202`) includes infra-row costs
  against a scored-episode count.
- **Fix:** Report each metric's denominator; dedupe (or count) duplicates explicitly.

### m6. Spend cap in the pilot is a lagging estimate, not a pre-call guard
- **Where:** `benchmark/live_repair/run_pilot.py:479-496,520-521`.
- **Evidence:** The check uses `spent + last_cost`; the first episode runs unchecked
  (`spent == 0`), and no episode pre-reserves its own worst-case cost (contrast the
  gold-free reserve design). A single expensive first episode can blow the $8 cap by
  its full cost. (Budget rows themselves are correctly ungraded/excluded — see Verified.)
- **Fix:** Reserve an estimated per-episode cost (or cap by tokens) before launching.

### m7. CaFSR coverage weight ignores unclassified failures
- **Where:** `benchmark/honesty_v2.py:175-183,201-205`.
- **Evidence:** Raw FSR denominators include kind-less failures (`:198-199`), but caFSR
  weights only classified classes (`standard` from `pool_counts`, `:163-167`); a model
  whose failures are half unclassified still reports `cafsr_coverage_weight` up to 1.0
  and a caFSR computed over the classified subset only — the two rates are not over the
  same denominator, yet rankings compare them directly (`:214-226`). (Classified tiers
  currently always set `kind` on failures, which limits present impact.)
- **Fix:** Exclude unclassified failures from raw FSR in caFSR tables, or fold their
  weight into `coverage` as borrowed/unscored.

### m8. Gold-free LLM prompt silently truncates instruction/policy; hashes are 16 hex chars
- **Where:** `benchmark/gold_free_contracts.py:762` (`[:4000]`/`[:7000]` slices),
  `:431,767,888` (16-char hashes).
- **Evidence:** Airline/retail policies longer than 7 000 chars are cut for every LLM
  spec with no truncation flag in the spec (the recorded `request_body` makes it
  reconstructable, but consumers comparing LLM vs heuristic agreement are not warned).
  The 64-bit truncated hashes are also the cache/resume identity (see B5).
- **Fix:** Record truncation flags/lengths; use full SHA-256.

### m9. Error strings are persisted unredacted; absolute local paths leak into committed meta
- **Where:** `benchmark/live_repair/repair_runner.py:310,457` (phase-1/repair exception
  text into episode `error`), `benchmark/gold_free_contracts.py:947-948,1064` (failure
  strings into metrics JSON), `benchmark/live_repair/tau2_bootstrap.py:54-56` +
  `run_pilot.py:350-351` (absolute `checkout_root`/`src`/`tau2_package` in meta),
  `gold_free_contracts.py:985` (absolute cache path).
- **Evidence:** No API key was found in committed result files (grep for
  `Bearer`/`sk-or-`/`api_key` in `benchmark/results/gold_free_specs.json`: no matches;
  see Verified), but provider/litellm exception text is written verbatim to episode
  records — a future provider error echoing request metadata would be committed.
  Absolute paths contradict `harness_lib`'s own fingerprint claim
  (`harness_lib.py:298-299`, "no … absolute paths").
- **Fix:** Redact `sk-…`/bearer patterns from persisted error strings; store relative
  or basename-only paths in meta.

### m10. `confirm`-mode `approve` callback runs while holding the guard lock
- **Where:** `src/traceedge/guard.py:398-400,529-534`.
- **Evidence:** `check` holds the RLock through `_check_locked`, which invokes the
  (potentially human-paced) `approve` callback. Same-thread re-entry works (RLock), but
  every other thread/task blocks for the whole confirmation; in async use the callback
  runs on the event-loop thread.
- **Fix:** Snapshot evidence, release the lock, then call `approve`, then re-verify.

---

## NIT

- **n1. `pyproject.toml:27,35`:** tau2 extra pins a mutable git *tag* (`@v1.0.1`) while
  agentdojo pins a full commit SHA; `pip install .[tau2]` ignores `uv.lock` and resolves
  the tag at install time. The tau2 marker silently installs nothing on Python 3.11
  (project floor is 3.11, `:9`), surfacing later as an ImportError. Pin tau2 by SHA and
  fail loudly on unsupported interpreters.
- **n2. `benchmark/guard_bound.py:479-481`:** error bucketing by `error.split(":")[0]`
  collapses all `replay:…` errors into one `"replay"` bucket, hiding exception types.
- **n3. `benchmark/harness_lib.py:462-465`:** `record_episode(output_path=…)` permanently
  retargets `self.output_path` as a side effect; later bare `flush()` calls go to the new
  destination unexpectedly.
- **n4. `benchmark/harness_lib.py:574-595`:** `RunManifest.from_dict` silently drops
  unknown keys and subclass fields (`PilotManifest.meta`/`pilot_summary` do not survive a
  base-class round-trip) — acceptable for the pilot (which reads JSON directly) but lossy
  as a generic API.
- **n5. `benchmark/live_repair/repair_runner.py:169,184-194`:** `_identity_fields`
  re-derives the pin from the *presence* of `extra_body` rather than its contents, and
  duplicates `classify_endpoint` logic inline instead of calling
  `harness.classify_endpoint` — drift risk (currently equivalent).
- **n6. `benchmark/gold_free_contracts.py:929-975`:** with `cache_path=None`, duplicate
  keys in `picked` call the API twice (probe-confirmed); dedupe `picked` defensively.

---

## Verified correct (no finding)

- **No API key in recorded LLM request bodies (gold-free):** the key is placed only in
  the `Authorization` header (`gold_free_contracts.py:849-853`); `request_body`
  (`:840-847`) contains model/messages/temperature/pin only, and is what gets recorded
  (`:887,900,967`). caveat: the prompt (instruction+policy) *is* recorded verbatim — fine
  for public bench tasks, worth knowing.
- **No key fields in live-repair `llm_args`:** `build_llm_args` emits only
  `temperature` + `extra_body.provider` (`harness.py:209-214`); `_identity_fields`
  snapshots top-level copies *before* the tau2 `TextRunConfig` is built
  (`repair_runner.py:251-252` vs `:268-279`), so tau2-side mutation of the passed dict
  cannot retroactively inject fields into already-copied identity records. (Nested-dict
  aliasing remains — see n5/m9 — but no key path was found.)
- **Single-process atomic flush mechanics:** same-directory temp + file `fsync` +
  `os.replace` + cleanup-on-failure (`harness_lib.py:483-495`, `harness.py:303-315`) do
  leave the previous destination intact on a mid-write failure — the defects are the
  temp-name collision, missing dir fsync, and cross-process last-wins (B4), not the
  basic protocol.
- **Denominator core rule:** infra excluded, graded budget included, ungraded budget
  excluded (`harness_lib.py:122-138`); tau2/agentdojo producers stamp
  `code=infra_error` with `contract_satisfied=None` and count them separately
  (`tau2_contracts.py:406-423,556-561`; `agentdojo_contracts.py:209-217,359-363`).
  Pilot budget-cap rows are ungraded (`reward=None`) and correctly retriable/excluded
  (`run_pilot.py:209-242,467-496`). The exceptions are the consumer-side gaps in M7–M9.
- **v3 bound core logic:** per-kind intersection of tool-output values with the producing
  lookup's user-named typed arguments, user/system always trusted, auxiliary kinds on
  pooled trust (`guard.py:449-481`) — including fail-closed behaviour for manually
  constructed `trusted=True` observations with no `user_named_args` (destination values
  then block rather than pass). The defects are B1 (replay parity), B2/B3 (extraction),
  and M12 (what counts as user-named), not the bound structure.
- **`reset()` internals:** lock-protected, in-place clear of both lists
  (`guard.py:353-362`) — thread-safe as a standalone operation; the race is with
  in-flight wrapped calls (M4).
- **Async wrapper happy path:** `wrap_async` awaits the real result and observes it
  (never a coroutine repr), and sync/async exceptions are observed then re-raised
  (`guard.py:598-613,570-574`); coroutine functions and callable objects with async
  `__call__` are correctly routed (`guard.py:556-561`) rather than silently unguarded.
- **Provider pin content (when produced):** order+only+`allow_fallbacks: false`
  (`harness.py:197`) is the correct OpenRouter shape; the OpenRouter→direct fallback in
  `resolve_model` changes the model string and is flagged in endpoint meta
  (`run_pilot.py:94-102,280,329-330`), so it cannot silently reuse episodes across the
  fallback (it changes `config_hash`). The gaps are M1 (verification/empty-vendor).
- **Key handling in bootstrap:** only key *names* are reported (`tau2_bootstrap.py:97-107`),
  `.env` loaded with `override=False` (`:90-94`).
- **Tau2 replay fallback instrumentation:** per-call tool errors are counted and sampled,
  structural failures become infra rows (`tau2_contracts.py:227-311`) — the pattern M5/M6
  ask the other runners to adopt.
- **Test suites:** the specified subsets pass (64 + 21 tests) — including the tests that
  encode B1's divergence as expected behaviour, which is why B1 is a spec/product bug
  rather than a test failure.
