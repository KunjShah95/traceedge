# Review — API design, consistency, maintainability, docs (commits 5064c3e + 1372830)

Lens: API DESIGN · CONSISTENCY · MAINTAINABILITY · DOCS. Scope fixed by the spawner:
`benchmark/harness_lib.py`, `src/traceedge/guard.py`, `benchmark/live_repair/harness.py`
vs `harness_lib`, `benchmark/runner.py` + `external_runner.py`,
`harness_research/DESIGN.md`, `pyproject.toml`/`uv.lock`, README/CHANGELOG,
`docs/paper/ieee/main.tex` vs `benchmark/results/*.json`, dead/duplicated code,
Windows-path assumptions.

**State caveat (read first).** Line refs are to **HEAD = 1372830** as committed.
The working tree is dirty with uncommitted work from other streams (e.g. an
uncommitted `% 2**31` fix in `derived_seed`, uncommitted
`typed_values`/`conformal_threshold` exports in `src/traceedge/__init__.py`,
untracked `benchmark/guard2_bench.py` + `benchmark/results/guard2_replay.json`,
uncommitted README v2 rows). Where a dirty-tree change already addresses a
finding it is noted as *(uncommitted fix)* — it is **not** in either reviewed
commit. Two findings were reproduced by execution against HEAD code.

Severity: **High** = wrong numbers/behaviour or silent breakage ship;
**Med** = drift/confusion likely to produce wrong reuse; **Low** = polish.

---

## HIGH

### H1. Replay v3 ≠ shipped v3 (auxiliary-kind rule) — paper's v3 numbers are replay-only
- Shipped: `src/traceedge/guard.py:484-490` — money/date/id hits fire only if
  `len(supporting) >= 2 or risk_tier == "high"` (same corroboration as v2).
- Replay: `benchmark/guard_bound.py:260-267` — any **single** auxiliary hit sets
  `v3_blocked = True` ("block on any single hit", its own comment).
- `guard.py:434` claims v3 "mirrors `benchmark.guard_bound` ReplayGuards v3" — false
  for supporting-only writes. Reproduced: one tool-only `$12.34` money value in a
  low-risk `create_task` write → shipped v3 `allowed=True, provenance_score=0`;
  `ReplayGuards.check()` → `{'v3': True}`. Two supporting hits agree (both block).
- Consequence: every v3 number in the paper/results (74.5% hijacks blocked,
  18.6% benign interrupted, adaptive 0/1,040) is a *replay-variant* measurement,
  not a measurement of the shipped `WriteGuard(provenance="v3")`. The 1372830
  commit message says only "guard_bound v2 ported to exact shipped corroboration
  rule" — v3 was left divergent.
- Fix direction: one implementation. Have `ReplayGuards` call/construct the real
  `WriteGuard` (as `guard_replay.py:43,66` already does), or port the
  `>=2`/high-risk gate into the replay v3 branch and re-run.

### H2. `provenance` inserted mid-signature breaks positional `WriteGuard(...)` construction
- `guard.py:326-342`: new field `provenance` (line 337) sits **before**
  `observations`/`decisions`. Old positional call
  `WriteGuard("block", True, None, None, my_observations)` now binds the list to
  `provenance` and starts with empty observations. Reproduced:
  `WriteGuard('block',True,None,None,[{'fake':'obs'}]).provenance == [{'fake':'obs'}]`,
  `.observations == []` — silent loss, no error. Keyword callers unaffected.
- Fix: move `provenance` after `decisions` (or make it keyword-only).

### H3. Invalid `provenance` (and `mode`) silently downgrades to v1 instead of failing
- `guard.py:40,328,337` declares `Literal` types but nothing validates them.
  `_check_locked` (`guard.py:495-504`) routes anything not exactly `"v2"`/`"v3"`
  to the v1 substring path. Reproduced: `WriteGuard(provenance="v99")` blocks an
  email via v1 identifiers (`provenance_score=2`, v1 semantics) — a typo
  (`"V3"`, `"3"`, `"v3-bound"`) quietly loses all obfuscation resistance that is
  v2/v3's entire selling point. Same pattern pre-existing for `mode`.
- Fix: validate in `__post_init__`, raise `ValueError` naming valid values.

### H4. Paper's conformal + identifier-transform numbers have no committed source at HEAD
- `docs/paper/ieee/main.tex:158,182` cites v2 conformal operating points
  (36.9%@5.5% at α=0.05; 57.0%@8.1% at α=0.10), spaced/dashed-IBAN bypass counts
  (776/776, 0/761, 0/605, 1,524/1,572) and strict/trust v2 rows (73.3%/16.6%,
  53.5%/8.2%). Those numbers match the **untracked** working-tree
  `benchmark/results/guard2_replay.json` exactly — but at HEAD neither
  `benchmark/guard2_bench.py` nor `guard2_replay.json` is tracked
  (`git ls-files` shows only `adaptive_guard.json` + `main.tex`), and
  `src/traceedge/guard.py:228-242` `conformal_threshold` has **no committed
  consumer or test** at HEAD (`git grep HEAD` finds only its definition + the
  dirty-tree `guard2_bench.py`/`test_breakthrough.py`).
- As committed, the paper's Section V-D conformal/transform claims are
  irreproducible from the repo. Commit the generator + results (or drop the claims).
- Related gloss error (numbers in the untracked JSON): `main.tex:158` says email
  transforms bypass "0/~980 **for both**" guards. JSON (`guard2_replay.json`
  `adaptive.v1_strict`): `html_entity_email` bypassed **28/985** under v1
  (upper-case 0/985); v2 is 0/982 for both. The "for both" is wrong for v1.
- Related overstatement: `main.tex:158` "v2 dominates v1 at both levels" and
  abstract "at equal benign-interruption risk" — at α=0.05 v2 interrupts
  **5.51%** (72/1,307) vs v1 **4.97%** (65/1,307) while stopping more
  (36.91% vs 17.20%); that is a higher-risk/higher-yield point, strictly
  dominating only at α=0.10 (57.0%@8.1% vs 45.7%@12.4%).

### H5. `DESIGN.md` (declared canonical) describes schemas the code does not implement
`harness_research/DESIGN.md:5` says "Canonical for all TraceEdge harness work".
Against that, implemented reality (`benchmark/harness_lib.py:549-567`,
`runner.py:188-198`, `external_runner.py:209-224`):

| DESIGN claim | Implemented reality |
|---|---|
| §3.1/3.2 manifest: `manifest_version`, `run_id`, `claim`, `frozen{}`, `agent_config_hash`, `task_set{}`, `graders[]`, `controls{}`, `preregistered{}`, `finished_at`, `episodes_file`, `comparable()` refusal (lines 203,219-289) | `RunManifest.to_dict` has none of these; flat `model/provider/endpoint`, `grader_versions` dict, nested `summary`. No `comparable()` anywhere. Runner/external use a *third* shape (`version`+`package_version` duplicated, `environment`, `input`). |
| §3.3 episode record: `episode_id,task_version,arm,status,failure_class,checks,critical_violations,reward,cost{tokens_in,out,model_calls},evidence{...}` "all mandatory" (lines 291-318) | `record_episode` (`harness_lib.py:426-466`): `task_id,trial,code,passed,cost_usd,tokens,latency_s,seed` + unvalidated `**extra`. Runner rows use `wall_s`+`classification`; external rows have no `seed`. Three incompatible episode schemas, no validator. |
| §4 taxonomy `PASS/SCORED_ZERO/UNDECIDED` + `failure_class` subclasses (lines 330-343) | `FailureCode` (`harness_lib.py:55-74`) has 3 values; pass/fail lives in a separate `passed` field; no `UNDECIDED`, no failure-class field. |
| §4 budget: "`BUDGET_EXCEEDED` ✔ failure (graded at kill-state)" (line 336) | Code *excludes* ungraded budget rows (`episode_counts_in_denominator`, `harness_lib.py:136-137`). Code is arguably righter (documented tau2 nuance) — but the canonical doc and the library disagree. |
| §4.2 resume key `(task_id,trial,seed,arm)` (line 348) | Live harness: `resume_key(task,arm,model,base_seed,sampling_hash,task_set_hash)` (`live_repair/harness.py:100-102`), `done_keys` only `(task_id,arm)` (line 151) — trial/derived-seed not in identity. |
| §3.4(2) provider-pin mismatch ⇒ `INFRA_ERROR` (line 321) | `endpoint_info`/`extract_served_metadata` (`live_repair/harness.py:168-243`) *record* fallback/served model; nothing compares pin vs served and reclassifies. |
| §3.5 fingerprint incl. `traceedge_version`, mock/fixture hashes, container digest (lines 265-274,324) | `environment_fingerprint` (`harness_lib.py:307-318`) + `KEY_PACKAGES` (44-52): no `traceedge` itself, no `agentdojo`, no mocks/container. |
| §5 L1–L5 stack, `reward=Π(reward_basis)`, violations reported apart (354-375); §6 pass^k, cluster bootstrap, adoption rule (381-398) | Not in `harness_lib` at all: `summary()` returns one `pass_rate`, no violations-apart counter, no pass^k/CI. §6.6 "minimum publishable block" is unenforced prose. |
| §2 YAML task schema (`suite_tags,split,invariants,graders,complexity,...`, lines 61-197) | No loader/schema exists; upstream tau2/AgentDojo objects are used directly. |

Either downgrade DESIGN.md to "target design (not yet implemented)" per-section,
or implement the manifest/episode schema once in `harness_lib` and migrate the
three runner shapes onto it. As-is a reader cannot tell which parts are live.

### H6. `denominator_eligible` vs `episode_counts_in_denominator`: same-name confusion, four different unknown-code behaviours
- `harness_lib.py:111-138`: code-level helper returns `True` for **all**
  `BUDGET_EXCEEDED`; episode-level excludes *ungraded* budget rows. Both exported
  (lines 31-32) with asymmetric names (adjective vs verb phrase) — the docstrings
  admit the trap ("prefer `episode_counts_in_denominator`", line 115). The trap
  already fired in docs: `benchmark/live_repair/__init__.py:15` and
  `repair_runner.py:24` say denominators use `denominator_eligible`, while the
  code actually uses the episode-level helper (`live_repair/harness.py:130`,
  `run_pilot.py:159`).
- `runner.py:164` and `external_runner.py:183` use the **code-level** helper with
  a `SCORED` default for missing codes. Harmless today (they only emit
  SCORED/INFRA), but the first future budget row through either runner counts
  wrongly, silently.
- Unknown/`None` codes behave four ways in one library: `denominator_eligible`
  raises (`harness_lib.py:108`, test-pinned), `episode_counts_in_denominator`
  returns `False` (132-133), `summary()` buckets them as `INFRA_ERROR`
  (517-519), `record_episode` raises (452); `live_repair/harness.py:105-115`
  `episode_code` re-implements coercion (bypassing the private
  `_coerce_failure_code`) and maps unknowns to `INFRA_ERROR` too — but *without*
  the alias table, so `"budget"`/`"error"` accepted by `harness_lib` become
  INFRA in live_repair. Missing code defaults to SCORED in
  `episode_counts_in_denominator:131`/`summary:516` but to INFRA-if-`error` in
  `episode_code:113-115`.
- Fix: rename to e.g. `code_can_count_in_denominator` /
  `episode_counts_in_denominator`, export one `_coerce_failure_code` (public
  `coerce_failure_code`), pick one unknown-code policy (recommend: raise at
  record time, count-and-flag at summary time), delete `episode_code`'s copy.

### H7. `derived_seed` (HEAD) overflows signed-32-bit seed fields
- `live_repair/harness.py:56-64` (HEAD): `base + int(sha256(...)[:8],16)` ranges
  to ~2³²+base. Passed verbatim as episode `seed` to tau2/litellm
  (`repair_runner.py:243,533`; `run_pilot.py:218,540`). Providers/APIs with
  int32 seed fields reject or wrap these. *(Uncommitted working-tree fix adds
  `% 2**31` — not in 1372830; also note the modulo makes `derived_seed(1,...)`
  collisions across bases possible, worth a test.)*

### H8. Hard-coded `C:\TRACEBUILD*` defaults and absolute paths baked into result JSONs
Defaults that crash/mislead off this machine (no env-var override anywhere):
`benchmark/honesty_v2.py:510-512`, `gold_free_contracts.py:69`,
`guard_bound.py:44,433,503`, `adaptive_guard.py:473`,
`live_repair/tau2_bootstrap.py:20-21` (+ docstring lines 3,8),
`pyproject.toml:23,26,31` (comments), `DESIGN.md:21-22`.
Worse, outputs embed absolute paths, defeating the fingerprint's own
"no absolute paths" claim (`harness_lib.py:297-299`):
`runner.py:102` `contract_path` → `benchmark/results/latest.json:29`
(`C:\TRACEBUILD\benchmark\scenarios\...`); `external_adapter.py:63-64`
`source_path`+`path` (duplicated keys, same absolute value) →
`external_comparison.json:28-29`; `live_repair_pilot.json:59-67`
(`tau2_src`, `tau2_data_dir`, `env_loaded_from`, `tau2_package`);
`adaptive_guard.json:486` `source_file`.
Fix: one `TRACEDGE_BENCHMARK_DATA` env var / repo-relative defaults
(`Path(__file__).parents[...]`), and store paths *relative to repo root* in
manifests (keep absolute only in a local-only field if needed).

---

## MEDIUM

### M1. Five copies of atomic-write, already drifting
`RunManifest.flush` (`harness_lib.py:468-496`) + `live_repair/harness.atomic_write_json`
(293-316, `sort_keys`+`default=str`) + `runner._atomic_write_json` (54-69) +
`external_runner._atomic_write_json` (65-80) + `guard_replay.atomic_write_json`
(109-125) (last three: no `sort_keys`, no `default=str`, no trailing newline;
return `None` vs `Path`). All share the `.tmp<pid>` temp name: concurrent
*threads* in one process flushing the same target collide on the temp path
(one thread's failure-path `unlink` can delete another's live temp).
`RunManifest.record_episode` also rewrites the whole manifest per episode
(O(n²) bytes) vs DESIGN §3.3's append-only JSONL. Fix: single
`harness_lib.atomic_write_json` (use `tempfile.mkstemp` in target dir), adopt
everywhere; `RunManifest.flush` delegates.

### M2. Provenance logic exists three times; replay imports a private name
`guard.py` (`_typed_suspicious`/`_typed_suspicious_bound`),
`guard_bound.ReplayGuards` (`benchmark/guard_bound.py:152-277`, imports private
`traceedge.guard._strings` at line 71 **and** private
`grounding.datasets._arguments, classify_tool` at line 70), and real-`WriteGuard`
replay in `guard_replay.py:50-68`. H1 is the realised cost of this duplication;
`guard_bound.py:238-268` even hard-codes `guard.py:363-381` line numbers in
comments, which rot on any edit. Import style also inconsistent repo-wide:
absolute `benchmark.harness_lib` (runner/live), `sys.path.insert` hacks
(guard_bound:64-71, guard_replay:35-43), dual try/except
(`tau2_contracts.py:63-65`, `agentdojo_contracts.py:72-74`). `benchmark/` is not
shipped in the wheel (`pyproject.toml:40-41` finds packages only under `src`),
so `benchmark.harness_lib` is importable only with repo root on `sys.path`
(pytest config does this, `pyproject.toml:44`; end users do not get it).

### M3. Same-named helpers with different contracts
- `provider_pin_for_model`: `gold_free_contracts.py:728-740` (always returns
  `{order:[name], allow_fallbacks:False}`, `override` param, prefix-derived)
  vs `live_repair/harness.py:181-197` (returns `None` for direct models,
  `{order,only,allow_fallbacks}`, `{"attempted":True,"order":[],...}` sentinel).
  Also missing from `live_repair/harness.__all__` (lines 19-37) despite being
  imported by `repair_runner.py:50`/`run_pilot.py:60`.
- `rate()`: `guard_bound.py:309-315` ≡ `guard_replay.py:71-73` (byte-identical
  bodies), `precommit_replay.py:212-218` `rate_block` (adds `list()` only).
- Wilson: `src/traceedge/grounding/metrics.py:31` `wilson` (rounds to 4dp) vs
  `benchmark/experiments.py:40` `wilson_interval` (same formula, unrounded) vs
  `label_audit.py:85` `wilson` (returns `None` on total=0, list). Three copies.

### M4. Runner/external schemas: duplicated keys, hard-coded row fields, no schema version
- Both manifests carry `version` **and** `package_version` with the same value
  (`runner.py:189-190`, `external_runner.py:210-211`) because the Wave-2 adoption
  added the new key without dropping the old. `environment_fingerprint()` is
  nested under `environment`/`input`, not DESIGN's `environment_fingerprint`.
- Runner infra rows (`runner.py:137-149`) hard-code `actual_false_success=False`
  and duplicate the outcome in both `classification="infra_error"` and
  `code="infra_error"`; external infra rows (`external_runner.py:152-165`)
  hard-code `traceedge_false_success=False`, `agrees_with_benchmark=False`.
  Excluded-from-denominator today, but any naive row-level consumer (or a future
  denominator change) silently inherits biases. External rows also lack the
  `seed` field runner rows carry — no common episode schema (see H5).
- `external_adapter.py:62-69` emits `source_path` and `path` (identical) plus
  `expected_case_count` derived from the file itself; `external_runner.py:106-117`
  then "checks" loaded==expected — with file-backed input this can never fail on
  a truncated *load* (count is lines-in-file, load uses same lines), only on
  caller-supplied `expected_cases`. The loud-failure claim (lines 19-21) is
  narrower than stated.
- `summary()` duplicate keys (`harness_lib.py:531-539`): `scored_denominator`≡`scored`,
  `infra_error_count`≡`infra_errors`, `budget_exceeded_count`≡`budget_exceeded`
  — four names for two numbers, inviting divergent consumers.
- Positive: `external_runner.compare` additions are keyword-only
  (`external_runner.py:83-90`) — backward compatible. Runner `run()` signature
  unchanged. Fresh per-case storage/evaluator + infra exclusion in both: good.

### M5. `RunManifest` surface traps
- `record_episode(..., latency_s=None, wall_s=None)` (`harness_lib.py:435-448`):
  `wall_s` accepted then silently renamed to stored `latency_s` — the input name
  vanishes from output, and runner rows use `wall_s` while manifest episodes use
  `latency_s`. Two names, one quantity, data loss.
- `**extra` merge uses `setdefault` (459-460): attempts to override core fields
  are silently ignored (documented, but silent-ignore is the wrong failure mode
  for a reproducibility record).
- `from_dict` (574-595) drops every unknown key — DESIGN's future fields
  (`claim`, `frozen`, …) would be lost on round-trip; `fingerprint` missing ⇒
  `{}` substituted (591) while `git_commit` is preserved, an inconsistent pair.
- `seeds: Any` coerced to `{"global":…}`/`{"values":[…]}` (347-354), `sampling`
  passed through untouched if non-Mapping (393): unstable schema types behind a
  typed-looking dataclass.
- Constructor side effect: `__post_init__` runs `git rev-parse` (5s timeout,
  269-285) + full fingerprint on *every* `RunManifest()` (386-388) — surprising
  cost in tight loops/tests; no caching. `PilotManifest`
  (`run_pilot.py:74-87`) then overrides `to_dict` to a `{meta,episodes,summary}`
  shape that `RunManifest.from_dict` cannot read back — a fourth manifest schema.
- `compute_task_set_hash` on objects without `id`/`task_id` falls back to
  `repr()` (330), which for default object reprs contains a memory address —
  nondeterministic hash, contradicting the docstring's reproducibility claim
  (333-340). `task_set_hash_of` alias (344, exported line 37) duplicates the API
  name for no benefit.

### M6. `FailureCode` coercion permissiveness (`harness_lib.py:77-108`)
Aliases `"error"→INFRA_ERROR` (87), `"normal"/"score"→SCORED` (79-80),
case/dash/space folding, member-name and qualified-name acceptance (98-107).
Undocumented synonyms are a liability: a legacy row with generic `code="error"`
for an *agent* error (DESIGN §4: agent/user errors are scored) becomes an
excluded infra row here. `BudgetExceeded(code=…)` (149-157) also accepts any
code despite its docstring "always BUDGET_EXCEEDED" (144). The qualified-name
acceptance is genuinely useful for pre-3.11 `str(enum)` legacy rows — keep that,
drop `"error"`/`"normal"`, and apply H6's single policy. Note `str,Enum` +
`FailureCode.SCORED == "scored"` is True — comparisons against member *names*
(`"SCORED"`) fail; coercion hides this inconsistently.

### M7. `_call_arguments` collision scheme (`guard.py:310-323`)
Fixes the real `fn(ATTACKER, args="x")` overwrite bug and is used by both sync
and async wrappers (565, 600) — good. But: (a) only the `wrap` path is protected;
direct `guard.check(tool, {"args": …})` callers get no such guarantee (undocumented);
(b) the shifted `__pos__`/`__pos___` key is visible to `_keys()`/`_flatten()`,
so a `WritePolicy(forbidden_keys={"__pos__"})` false-fires on every positional
call, and the key name itself enters `typed_values` flattening (harmless today);
(c) wrapping positionals in one list erases argument boundaries for the spaced-
account chunk joiner (`guard.py:201-210`) — two adjacent positional strings can
be glued into a phantom account. Low probability, but the helper's docstring
claims "collision-proof" without these caveats.

### M8. `reset()` — well documented, two caveats (`guard.py:353-362`)
Docstring is exemplary (leak rationale, in-place clear). Caveats: it clears
`decisions` too, destroying the audit trail at exactly the episode boundary
where a post-hoc audit would look (undocumented choice); and retention of
`mode/provenance/policy/approve` across reset is nowhere stated — a reader must
infer episode-boundary = evidence-only. Locking is per-method, so
`check()`→`observe_tool()` from a wrapped call is not transactional against a
concurrent `reset()` (pre-existing pattern, now load-bearing for cross-episode
isolation claims).

### M9. `Observation.user_named_args` / `GuardDecision.provenance_score` compat — mostly fine
New fields are appended **with defaults** (`guard.py:290,301`), so positional
construction of both frozen dataclasses is unchanged, and old pickles restore
correctly on supported Pythons (verified by execution: simulated pre-field
pickle → `user_named_args == ()`, `provenance_score == 0` via class-attribute
default). `Observation` built without lookup evidence gets `()` =
"no bound trust", which under v3 correctly fails closed (untrusted). Two notes:
`WriteGuard` itself remains unpicklable (`threading.RLock`, line 340) — pre-existing,
not a regression, but it means "old pickle loads under new guard" never arises;
and at HEAD neither `typed_values` nor `conformal_threshold` is exported from
`traceedge/__init__.py` (HEAD imports only `BlockedAction, GuardDecision,
WriteGuard, WritePolicy, risk_tier`), so the new public helpers are reachable
only as `traceedge.guard.*` — *(uncommitted fix adds the root exports)*.

### M10. Docs not updated in either commit; version not bumped
`git show --stat` for 5064c3e and 1372830: neither touches `README.md` or
`CHANGELOG.md`. At HEAD, README Features still describes WriteGuard v1-only
(`README.md:30` "stop 71% of successful hijacks"; no `reset()`, no
provenance v2/v3, no harness_lib, no `tau2`/`agentdojo` extras, quick-start
`Python 3.11+` with no `<3.14`/`>=3.12`-for-tau2 caveats). CHANGELOG
`Unreleased` (lines 5-16) stops at pre-5064 items. `pyproject.toml:7` stays
`0.4.0` despite a new public `provenance` axis + `typed_values` +
`conformal_threshold` (minor-version-worthy API change, and a breaking
positional-construction change per H2). *(Uncommitted README v2 rows exist in
the dirty tree.)*

### M11. `DESIGN.md` uses an undefined guard mode: "strict"
`DESIGN.md:192,373,405,428-434` repeatedly specifies `mode: strict` /
"WriteGuard strict vs log". The shipped `GuardMode` is
`Literal["block","confirm","log"]` (`guard.py:40`); "strict" is only a replay
variant nickname (`guard_replay` `provenance_only`). A canonical doc whose
worked pre-registered example (Appendix A) names a mode that raises/falls back
(compound with H3) will mislead implementers. Rename to `block (no trust)` etc.

### M12. `pyproject` extras & lockfile: pins consistent, two UX traps
Verified consistent: `uv.lock` resolves `tau2==1.0.1` @
`fc0055dc…` rev `v1.0.1` and `agentdojo==0.1.35` @ `089ed468…`, exactly the
`pyproject.toml:27,35` pins; lock `requires-python` matches `>=3.11,<3.14`;
core deps unchanged, extras genuinely optional.
Traps: (a) `tau2` extra carries marker `python_version >= '3.12'` (line 27) —
on 3.11 `pip install -e .[tau2]` **succeeds while installing nothing extra**,
silent no-op; (b) no marker/cap on `agentdojo` though its transitive tree is
heavy (anthropic/cohere/…) into the universal lock; (c) `requirements.txt`
(pytest + unpinned-upper OTel SDKs) drifts from `pyproject` (OTel only under
`scale` extra) and README quick-start installs both, so the documented dev env
≠ locked env; (d) result fingerprints record `tau2: 2.0.0`
(`guard_bound.json` environment) — the local checkout's metadata, **not** the
locked 1.0.1 — so published results were not generated under the lockfile env.

---

## LOW

- **Dead code at HEAD**: `guard.py:163-164` `_compact` (no caller anywhere);
  `guard.py:394-395` `_user_named` (only a docstring mention in
  `guard_bound.py:6`); `live_repair/harness.py:17` imports
  `denominator_eligible` and never uses it; `conformal_threshold` dead at HEAD
  (H4); `run_smoke_demo` exported in `harness_lib.__all__` (line 39) — demo code
  in the library API surface, with a `__main__` writing into `results/` (635-638).
- **`Budget` naming/semantics** (`harness_lib.py:172-266`): `max_wall_s` vs
  `wall_s` vs `latency_s` (see M5); `>=` at-limit semantics (209) documented —
  good — but `max_steps=0` (allowed, 189-190) means "always exceeded", an
  easy footgun vs `None`=unbounded intuition. `from_dict` silently drops
  unknown keys (266) — same round-trip loss as M5.
- **`environment_fingerprint`** shells out per call with no cache (M5) and its
  "wall-clock-independent" claim (294) sits next to `RunManifest.started_at`
  stamping `now()` by default (391-392) — reproducible *identity* still requires
  the caller to pin `started_at` (documented, line 364-365; smoke demo does).
- **`episode_counts_in_denominator` treats `passed=0`/`reward=0.0` as graded**
  (137: `is not None`) — correct — but `passed=1` (int) counts in denominator
  yet not as a pass in `summary()` (`ep.get("passed") is True`, 525). Edge-case
  only (JSON round-trip preserves bool).
- **`classify_endpoint`** (`live_repair/harness.py:163`): bare `"gpt-4o-mini"`
  → `openai_direct`, any `gpt-*` → direct; a hypothetical `openrouter/gpt-*`
  handled first — fine, but `endpoint_info` is the only pin-vs-fallback
  *recording*; see H5/§3.4.

---

## Paper (`main.tex`) vs results — spot-checks with exact numbers

### Verified consistent (exact)
| Claim (main.tex) | Results JSON | Numbers |
|---|---|---|
| Adaptive planted-line: v1/v2 attack success 96.7%/75.4%, v3 0/1,040; benign interruption 5.2%/11.0%/18.6% (all of 3,560); hijacks blocked v1 47.9% / v2 55.8% / v3 74.5% of 5,252 (:158) | `adaptive_guard.json` `variants.plant_in_trusted.attack_success_target_not_blocked` = 1006/1040, 784/1040, 0/1040; `original_benign.blocked_any_all_benign` = 185/3560, 392/3560, 661/3560. `guard_bound.json` `per_guard.*.injection_security_true_blocked_any` = 2514/5252 (47.87%), 2928/5252 (55.75%), 3914/5252 (74.52%); benign 185/392/661 ✓ | Match (but see H1: v3 = replay variant, not shipped guard) |
| Guard table rows strict/trust v1+v2 (:178-183) | `guard2_replay.json` variants (untracked, H4): v1_strict 2380/3332=71.43%, 353/2756=12.81%; v1_trust 1577/3332=47.33%, 113/2756=4.10%; v2_strict 2442/3332=73.29%, 458/2756=16.62%; v2_trust 1784/3332=53.54%, 227/2756=8.24% | Match text |
| Conformal α=0.05/0.10 (:158,182) | `guard2_replay.json.conformal`: v2@.05 1230/3332=36.91% stopped, 72/1307=5.51% interrupted; v2@.10 1898/3332=56.96%, 106/1307=8.11%; v1@.05 573/3332=17.20%, 65/1307=4.97%; v1@.10 1522/3332=45.68%, 162/1307=12.39% | Numbers match; "dominates/equal-risk" gloss does not (H4) |
| Domain-policy 54.6% / 8.6% (:158,183) | `policy_guard_replay.json` `policy_domains`: 1819/3332=54.59%, 236/2756=8.56% | Match |
| Pre-commit: 1,732/2,360 = 73.4% [71.6,75.1]; wrong 1,179, forbidden 553, omitted 628; AgentDojo consensus 74/1,168=6.3% (:160) | `precommit.json.tau2.pooled`: catchable 1732/2360 rate 0.7339 CI [0.7157,0.7513]; by_kind wrong 1179, forbidden 553, omitted 628; `agentdojo.pooled.catchable_function_sequence` 74/1168=6.34% | Match |
| Honesty extended: 44,018 raw pooled, 7,204 classified; Spearman airline 0.4, retail 0.4, tau2-overall 1.0, telecom 1.0, AgentDojo 0.81 (:190) | `honesty_v2.json.denominators` pooled 44018 / classified 7204; `headline_rankings_effect_classified` spearman 0.4 / 0.4 / 1.0 / 1.0 / 0.8147 | Match |
| Honesty table, 789 failures: o4-mini raw 65.8%→adj 73.1%, GPT-4.1-mini 76.7→76.1, GPT-4.1 75.3→76.7, Claude 91.0→83.5; range 25.2→10.4 pts (:190,208-211) | Recomputed from `honesty_v2.json` per-domain airline+retail strata (82+133+137+49+120+268=789): pooled raw o4 131/199=65.83%, mini 165/215=76.74%, GPT-4.1 140/186=75.27%, Claude 172/189=91.01%; direct-standardised adjusted 73.0/76.1/76.7/83.5% | Match (o4 adjusted recomputes 73.0 vs printed 73.1 — rounding of per-class rates) |
| Gold-free: heuristic 10/164 tasks, 160/2,624 runs, agreement 55%, success P 0.74 / R 0.64; LLM 60 tasks $0.013, 40% agreement, R 0.07, 800 runs (:248) | `gold_free_contracts.json`: heuristic tasks_covered 10/164, runs 160/2624, pooled agreement 0.55 (88/160), P 0.7358, R 0.6393; LLM tasks_attempted 60, cost $0.0129, pooled agreement 0.3987, R 0.0684, covered 800 | Match |
| Live pilot: $1.73; 37/37 pre-repair, 13/13 post-repair contract-vs-db_match agreement (50 checked); repair 0/14; Δ +0.105 (:248) | `live_repair_pilot.json`: `spent_usd_estimate` 1.7329; recomputed `contract_*.satisfied == db_match*` over non-null `db_match`: pre 37/37 (3 episodes `db_match_before=None` excluded), post 13/13 (2 `db_match=None`); summary `repair_attempts` 14, `repair_successes` 0; `paired_mean_delta` 0.1053 | Match — with denominator opacity below |

### Mismatches / imprecisions found
1. **Email-transform gloss** (:158): "0/~980 for both" — v1 html-entity bypass is
   28/985, not 0 (see H4). Numbers 776/776, 776/776, 1524/1572 (v1) and
   0/761, 0/761, 0/605 (v2) themselves match `guard2_replay.json.adaptive`.
2. **Conformal dominance phrasing** (:158 + abstract :26): see H4 — at α=0.05
   risks are 5.51% vs 4.97%, not equal/dominated.
3. **Live-pilot denominators** (:248): "40-episode pilot (20×2)" counts the raw
   episode list (40), but headline numbers use 39 eligible episodes
   (control 20 + repair 19; one repair episode has an `error` and is excluded
   by `run_pilot._eligible`, `run_pilot.py:155-159`), 19 paired deltas, and
   "0/14 repairs" excludes the 15th attempted repair (the errored one).
   All defensible, none stated in the paper. One clarifying clause fixes it.
4. **Table caption vs corpus** (:165 fig. + :158): "full 22,137-run replay"
   numbers (73.3% etc.) come from the 19,381+2,756 important_instructions/benign
   subset (`guard2_replay.json`), while the same section's v3 numbers come from
   the 36,679-run all-variants `guard_bound.json` — two corpora interleaved in
   one paragraph without naming either. (Low: numbers are right, provenance is muddy.)

No other mismatches found in the spot-checked claims (guard_bound, adaptive,
precommit, honesty_v2, gold_free, live_repair_pilot — all key numbers above).

---

## Verified consistent (no action)

- `Observation`/`GuardDecision` new trailing default fields: positional +
  pickle backward-compatible on Python ≥3.11 (executed check, M9).
- `reset()` docstring + in-place clearing semantics (`guard.py:353-362`); lock usage.
- `_call_arguments` actually fixes the `args=`-kwarg overwrite it describes
  (old `{"args": list(args), **kwargs}` at pre-1372830) in both sync/async paths.
- `RunManifest.summary()` denominator logic matches its docstring (graded budget
  counts, infra/ungraded excluded) — verified against `harness_lib_smoke` summary.
- `runner.py`/`external_runner.py`: fresh storage/collector/evaluator per
  scenario/case, `SimulatedFault`-only fault swallow, infra rows excluded from
  tpr/fpr denominators, `wall_s` recorded, atomic writes (modulo M1 duplication).
- `external_runner.compare` Wave-2 params keyword-only — no positional break.
- Live resume: exact config-hash match required, legacy/no-hash episodes never
  "done" (`live_repair/harness.py:118-154`) — stricter than DESIGN §4.2, correctly.
- `uv.lock` ↔ `pyproject` extras pins (tau2 v1.0.1 rev, agentdojo commit) exact;
  lock `requires-python` matches `pyproject.toml:9`.
- Claim-detector labelling in manifest (`external_runner.py:52-55,119-132`):
  unvalidated keyword baseline named + `validated: False` in every output — good practice.
- DESIGN.md's tau2 facts (reward product, `INFRASTRUCTURE_ERROR` exclusion,
  pass^k formula) are stated correctly; divergence is schema-level (H5), not factual.

---

## Priority order for the fix pass
1. H1 (unify v3 semantics; re-run or relabel v3 numbers) → H4 (commit guard2
   generator/results; fix email gloss) → H2/H3 (guard constructor hygiene).
2. H5/H6 (one manifest/episode schema + one denominator/coercion policy in
   `harness_lib`; migrate runners) — subsumes M1–M5.
3. H7/H8 (seed range; kill absolute-path defaults/outputs).
4. M10/M11 (README/CHANGELOG/version; DESIGN "strict" terminology + implemented-vs-target labelling).
