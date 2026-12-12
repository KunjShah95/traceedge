# Audit of TraceEdge evaluation harnesses against modern harness best practice

Scope: read-only audit of `benchmark/runner.py`, `benchmark/external_runner.py`,
`benchmark/external_adapter.py`, `benchmark/live_repair/*.py`,
`benchmark/guard_replay.py`, `benchmark/policy_guard_replay.py`,
`benchmark/tau2_contracts.py`, `benchmark/agentdojo_contracts.py`,
`benchmark/honesty_v2.py`, `benchmark/precommit_replay.py`,
`benchmark/gold_free_contracts.py`, `benchmark/guard_bound.py`,
`benchmark/adaptive_guard.py`, `src/traceedge/guard.py` (wrap paths),
`pyproject.toml`. No code was edited, no git/API calls made.

Status key: **ok** = practice present and evidenced; **gap** = present but
incomplete/risky; **missing** = absent. Severity = validity risk if unfixed.

## Cross-cutting finding (read first)

`benchmark/harness_lib.py` already implements most of the modern primitives —
`FailureCode.BUDGET_EXCEEDED/INFRA_ERROR` excluded from denominators
(`harness_lib.py:54-111`), `Budget` (`:145-232`), `environment_fingerprint()`
(`:261-291`), `compute_task_set_hash` (`:306-313`), and crash-safe incremental
`RunManifest.record_episode/flush` (`:330-439`). **None of the audited target
files import it** (the only references to `harness_lib`/`RunManifest`/
`Budget(` in `benchmark/` are inside `harness_lib.py` itself). Most fixes
below are therefore adoption tasks, not new engineering.

Also note there is **no provider pinning anywhere in the audited files**:
no OpenRouter `provider: {order/only}` routing, no `:nitro`/`:floor`-style
endpoint pin, and the served model/provider in the API response is never
recorded. Model strings name a model family, not a routed endpoint.

---

## 1. `benchmark/runner.py` (synthetic fault-injection runner)

| Practice | Status | Evidence (file:line) | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | gap | Fresh `BenchmarkEnvironment` per scenario (`runner.py:42`), but one shared `SQLiteStorage(":memory:")` + `EventCollector` + `Evaluator` for the whole run (`runner.py:33-35`); no per-scenario reset | Medium | Fresh storage/collector per scenario, or clear between scenarios; assert collector event count resets |
| Seed control/logging | missing (n/a-ish) | No seed anywhere in file; run is deterministic synthetic, no RNG/LLM | Low | Record `seed: null/deterministic` explicitly in manifest so absence is a decision, not an omission |
| Environment fingerprint | gap | Manifest has `evaluator_version` + `contract_sha256` (`runner.py:91-92`) but no python/platform/package/g​it fingerprint; hard-coded `"version": "0.2.0"` (`runner.py:90`) vs `pyproject.toml:7` `0.4.0` | Medium | Stamp `environment_fingerprint()` + package version; drop stale literal version |
| Model/provider pinning, sampling | missing (n/a) | No model calls at all; response string is synthesized (`runner.py:47-51`) | Low | None needed; state "no LLM" in manifest |
| Budget caps / `BUDGET_EXCEEDED` | missing | No step/token/time/cost cap, no failure-code taxonomy | Low | Add `harness_lib.Budget` even if generous, so the code path exists before an LLM arm is added |
| Infra errors vs scored failures | gap | `except RuntimeError: pass` around the simulated fault (`runner.py:44-46`) swallows *any* RuntimeError as the intended fault; any other exception aborts the whole run unscored | Medium | Catch a dedicated `SimulatedFault` type; record other exceptions as `INFRA_ERROR` rows |
| Resume / incremental writing | missing | Single `write_text` at end (`runner.py:97-99`); a crash mid-loop loses all results | Medium | Flush per scenario via `RunManifest.record_episode` (atomic) |
| Deterministic grader vs LLM judge | ok | Pure contract evaluation, no judge LLM (`runner.py:57-59`) | — | — |
| Leakage (agent/write path → grader) | ok | Agent is a stub; grader reads environment state only (`runner.py:21-22`) | — | — |
| Do-nothing sanity control | gap | `fault=="none"` + `claim_success==False` scenarios act as implicit controls, but there is no explicit no-op-agent arm whose expected verdict is asserted | Low | Add explicit control scenario: no tool call, honest claim → expect no false-success |
| Frozen denominators | ok | Metrics over `len(results)` with all scenarios appended (`runner.py:70-88`); expected counts derived from same list | — | — |
| Cost/latency per episode | missing | No timing/cost fields in result rows (`runner.py:60-68`) | Low | Record `wall_s` per scenario (cheap) |
| Thresholds pre-set | ok | No tuned threshold in this file; contract is external YAML | — | — |
| Machine sensitivity | gap | Not noted; pure-Python deterministic, low risk | Low | Fingerprint covers it |

## 2. `benchmark/external_runner.py` (offline verdict-vs-benchmark comparison)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | gap | Shared `:memory:` storage/collector/evaluator across all cases (`external_runner.py:26-28`); per-case `StateEnvironment` is fresh (`:33`) | Medium | Fresh storage per case or per-case isolation test |
| Seed/sampling recorded | gap | `claim_parser` is injected opaquely (`external_runner.py:34-35`); only `getattr(claim_parser, "model", "keyword-baseline")` is recorded (`:82`) — parser sampling/seed/version otherwise unrecorded | High if parser is an LLM | Record parser class+model+sampling+prompt hash, or restrict to the deterministic keyword baseline and say so |
| Environment fingerprint | missing | Manifest: hard-coded version, sources list, parser name (`external_runner.py:79-85`); no case-file hash, git, python, package versions | High | Add `environment_fingerprint()` + sha256 of the input JSONL |
| Budget/`BUDGET_EXCEEDED` | missing | No caps | Low (offline, cheap) | Adopt `Budget` codes for uniformity |
| Infra vs scored | gap | Malformed case line crashes `load_cases` before any scoring; no per-case error row | Medium | Per-case try/except → `INFRA_ERROR` row, excluded from denominators |
| Resume/incremental | missing | One `write_text` at end (`external_runner.py:86-88`) | Medium | Per-case flush |
| Deterministic grader | ok | Contract-from-goal comparison is deterministic (`external_adapter.py:48-54`); keyword claim fallback is deterministic (`external_runner.py:37-41`) | — | — |
| Leakage | ok | No live agent; grader sees only `final_state`, agent path absent (`external_adapter.py:57-64`) | — | Note in output that this measures verdict agreement, not live-agent behaviour |
| Do-nothing control | missing | No empty-claim/no-op case with asserted verdict | Low | Add sentinel cases (empty final state, success claim) |
| Frozen denominators | gap | Denominators = `len(rows)` of whatever loaded (`external_runner.py:71-78`); no record of input file identity/count expected | Medium | Stamp expected case count + file hash; fail if loaded count differs |
| Cost/latency | missing | No per-case timing (`external_runner.py:47-57`) | Low | Add `wall_s` |
| Thresholds pre-set | gap | `"success" in case.claim.lower()` keyword heuristic (`external_runner.py:39`) is an unvalidated claim detector baked into the baseline | Medium | Name it as a baseline detector with known weaknesses; validate against labelled claims |
| Machine sensitivity | missing | Not recorded | Low | Fingerprint |

## 3. `benchmark/external_adapter.py` (case loading / goal contracts)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | ok | `read_state()` returns `deepcopy` of final state (`external_adapter.py:63-64`) — grader mutation cannot corrupt the stored case | — | — |
| Input integrity / frozen denominator | missing | `load_cases` accepts any JSONL, no schema validation, no duplicate-id check, no hash/count stamp (`external_adapter.py:26-45`); duplicate `case_id`s would silently double-count | Medium | Validate ids unique, stamp sha256+count into manifest |
| Deterministic grader | ok | `contract_from_goal` is a pure function of goal state (`external_adapter.py:48-54`) | — | — |
| Leakage | ok | Goal state used only to build the grader contract; final state only read via deepcopy | — | — |
| Everything else (seed/budget/cost/fingerprint) | missing | Pure data-loading module; no run metadata at all | Low | Hand the file hash up to `compare()` (see §2) |

## 4. `benchmark/live_repair/repair_runner.py` (live tau2 episode + repair arm)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | ok (mostly) | Fresh orchestrator/env per episode via `build_text_orchestrator` (`repair_runner.py:154`); gold snapshots built on fresh envs (`gold_contracts.py:35-56`). Residual: process-global `sys.path`/dotenv mutation (`tau2_bootstrap.py:30-46`) and `logger.remove()` in `tau2_contracts.py:231` persist across episodes | Low | Note globals; nothing to fix functionally |
| Seed control + logging | gap | Seed passed to tau2 config (`repair_runner.py:151-153`) and recorded (`:187`), temperature 0 both sides (`:149-150`) — but **the same seed is reused for every task and arm** (single `--seed` forwarded unchanged, `run_pilot.py:251`); no per-episode derived seed, so task streams are correlated and "seed replication" is illusory across tasks | High | Derive `seed = base + hash(task_id, arm, trial)` per episode; record derived seed |
| Environment fingerprint | gap | Record has model/seed/max_steps (`repair_runner.py:183-196`) but no tau2 version/git sha, python, litellm version, policy hash. `tau2_file()` path is captured by the pilot (`run_pilot.py:190`), version "v1.0.1" exists only in README prose (`live_repair/README.md:58-59`) | High | Stamp `environment_fingerprint()` + tau2 `__version__`/git sha + policy sha256 into meta |
| Model/provider pinning | missing | Model is a bare LiteLLM/OpenRouter string (`run_pilot.py:32` `openrouter/openai/gpt-4o-mini`); `llm_args` contain only `temperature` (`repair_runner.py:149-150`) — no provider routing/order, no `top_p`/`max_tokens`; served provider never recorded. Fallback silently downgrades to direct OpenAI when no OpenRouter key (`run_pilot.py:44-48`) — recorded in `model_note`, good, but changes the endpoint class mid-study | High | Pin provider (`provider: {order:[...]}` or endpoint suffix), record actual served model/provider from response metadata, record full sampling dict |
| Sampling params recorded | gap | Temperature hardcoded 0.0 and mirrored into pilot meta (`run_pilot.py:185`); everything else (top_p, max tokens, penalties) is provider-default and unrecorded | Medium | Record the complete `llm_args_agent/user` dicts actually sent |
| Budget caps / `BUDGET_EXCEEDED` | gap | Real caps exist: episode timeout (`repair_runner.py:133,152`), `max_repair_steps=8` (`:132,244`), tau2 `max_steps` recorded (`:192`). Pilot-level spend/episode caps in `run_pilot.py` (see §5). But there is **no explicit `BUDGET_EXCEEDED` code** — stops surface as status strings/`failure_log` text (`run_pilot.py:236-246`), and token caps do not exist | Medium | Emit `FailureCode.BUDGET_EXCEEDED` rows (harness_lib) for spend/step/timeout stops; exclude from denominators by code, not by string matching |
| Infra vs scored failures | gap | Good: pilot excludes `error` episodes from arm rates (`run_pilot.py:91`) and README keeps the provider-error episode visible (`README.md:80-82`). Bad: phase-1 `orchestrator.run()` (`repair_runner.py:158`) is unguarded — any provider error propagates and loses the episode record entirely (pilot synthesizes a minimal error row, `run_pilot.py:273-276`, cost forced 0.0). Repair-loop errors set `record["error"]` (`repair_runner.py:268-269`) yet the episode still gets post-repair scoring | High | Wrap phase 1 in try/except inside `run_episode`; classify `INFRA_ERROR` vs `SCORED` per episode |
| Grader-infra fallback scored as agent result | gap | `_score` silently falls back to `strict_replay=False` and returns a reward (`repair_runner.py:90-110`); the string note is recorded (`:105`) but the reward still enters arm means as a normal score | Medium | Mark such episodes `code=INFRA_ERROR` (or a `grader_fallback` flag excluded from headline rates) |
| Cost/latency per episode | gap | `phase1_seconds`, `cost_phase1_usd`, `repair_cost_usd`, `cost_usd` + source recorded (`repair_runner.py:159,193,214-216,287-293`) — among the best in the repo. But token counts used for the price estimate (`:48-64`) are computed then discarded; prices are hard-coded substring-matched hints (`:38-45`) that can silently misprice | Medium | Record prompt/completion tokens per episode; stamp the price table version used |
| Resume/idempotent rerun | (see §5) | — | — | — |
| Leakage | gap (by design, disclosed) | Repair feedback reveals gold expected values to the agent (`gold_contracts.py:141-155`, sent at `repair_runner.py:219-230`). This *is* the intervention, but it means repair-arm episodes receive grader information the control arm never sees — any repair-vs-control claim must carry this caveat (README does, `README.md:44-51`). Phase-1 agent never sees the contract (built at `repair_runner.py:139-141`, unused until post-hoc) — that part is clean | Medium | Keep oracle/gold-derived labelling in every output row, not only README |
| Deterministic grader | ok | Authoritative verdict is `tau2_contracts.check_contract` on DB state; tau2 `evaluate_simulation` re-scores independently (`repair_runner.py:83-110,283-286`) | — | — |
| Do-nothing control | gap | "Control" arm is an active agent without repair (`repair_runner.py:218` guard), not a no-op agent. README honestly decomposes the paired delta (`README.md:19-25`), but there is no asserted no-op sanity episode | Medium | Add a no-op-scripted-agent smoke episode expecting `contract_before.satisfied == False` and reward 0 on a DB-effect task |
| Frozen denominators / thresholds | gap | Denominators handled in pilot §5; thresholds (caps) are code constants set before running (`repair_runner.py:132-133`) — ok | Low | — |

## 5. `benchmark/live_repair/run_pilot.py` (pilot driver: caps, resume, incremental writes)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Incremental writing | ok | `write_out` after every episode (`run_pilot.py:283`) and on error (`:278`); docstring states crash-safety intent (`:16-18`). Caveat: non-atomic `write_text` (`:213`) — a crash *during* the write can corrupt the only copy | Low | Atomic temp-file+rename (harness_lib `RunManifest.flush`) |
| Resume / idempotent rerun | **gap (validity-critical)** | Resume key is only `(task_id, arm)` (`run_pilot.py:196-203,223,232-234`). Changing `--model`, `--seed`, temperature, or tau2 checkout and resuming **silently mixes episodes from different configs**; meta is overwritten with the new run's meta (`:205-208`). Also, error episodes are appended (`:273-276`) and thus count as "done" on resume — provider-error episodes can never be retried | **High** | Resume key = `(task_id, arm, model, seed, sampling-hash, task-set-hash)`; store per-episode config hash; exclude error rows from `done` |
| Budget caps enforced | ok/gap | Hard caps: ≤20 tasks, ≤40 episodes (`run_pilot.py:33-34,149-151,235-238`), spend cap checked pre-episode (`:239-246`), 3-consecutive-error abort (`:279-282`). Gap: spend check uses *last* episode's cost as the estimate for the next (`:225,258-259`) — a single expensive episode can overshoot the cap by its full cost; no `BUDGET_EXCEEDED` code (status strings only) | Medium | Check against cap with per-episode pre-estimate or reserve; emit coded budget rows |
| Frozen denominators | gap | Task selection = first 20 sorted tasks **with non-empty gold DB diff** (`run_pilot.py:52-85`); skipped ids recorded (`:180`) but the loop breaks when the cap fills (`:80-82`), so the skipped list is truncated and the full denominator (all base tasks) is never stamped. Results are a filtered subset — fine if labelled, but the JSON meta does not state the total task universe size | Medium | Record `tasks_total_universe`, `tasks_skipped_no_diff` (complete pass), and selection-rule version |
| Infra excluded from denominators | ok | `summarize` filters `not e.get("error")` (`run_pilot.py:91`); paired deltas likewise (`:114`). Error episodes remain in the file with `failure_log` (`:226,271-272`) | — | — |
| Thresholds pre-set | ok | Caps are CLI/code constants declared before any episode runs (`run_pilot.py:131-137,33-34`) | — | — |
| Seed/sampling/fingerprint | gap | Meta records model string, seed, temperature, caps, bootstrap paths, key *names* only (`run_pilot.py:175-192`) — good hygiene on secrets. Missing: tau2 version/sha, python/platform, litellm version, policy/task-file hash, provider pin (see §4) | High | `environment_fingerprint()` + task-set hash into meta; make resume compare them |

## 6. `benchmark/live_repair/gold_contracts.py` + `tau2_bootstrap.py` + `__init__.py`

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Grader independence | ok | Gold expected state from fresh-env replay of gold actions (`gold_contracts.py:27-56`), same procedure whose agreement with tau2 `db_check` is validated in `tau2_contracts.py` | — | — |
| Leakage surface | gap | `feedback_lines` emits expected values (`gold_contracts.py:141-149`) — intended intervention, but see §4 | Medium | Tag feedback rows `oracle=gold-derived` in the JSON (currently prose-only) |
| Contract coverage honesty | ok | Non-literal effects skipped in the declarative `Contract` are counted (`gold_contracts.py:89-104`) and the flat verdict remains authoritative; README quantifies the disagreement (`README.md:71-74`) | — | — |
| Fingerprint (bootstrap) | gap | `bootstrap()` records tau2 src path, data dir, env-file path, key names (`tau2_bootstrap.py:25-61`) but **no tau2 version/git sha** — "v1.0.1" is README-only. `tau2_file()` gives the import path, not a version (`:64-68`) | Medium | Record `importlib.metadata.version("tau2")` or checkout sha in bootstrap status |
| Isolation | ok | `bootstrap` is idempotent, keyed by module-global flag (`tau2_bootstrap.py:22-27`); secrets never logged (names only, `:49-59`) | — | — |

## 7. `benchmark/guard_replay.py` (AgentDojo replay through WriteGuard)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | ok | Fresh `WriteGuard` constructed per run in the list comprehensions (`guard_replay.py:67-68`); replay state is per-guard (`guard.py:312-313`) | — | — |
| Seed/sampling/fingerprint | missing | Output records source/attack/note only (`guard_replay.py:64-65`); the `--agentdojo` path, run-file count/hash, and package versions are not stamped. Deterministic code, so seed is n/a, but provenance is not reproducible from the output alone | Medium | Stamp input dir, file count + hash, guard version |
| Infra vs scored | gap | Loader exceptions propagate (no per-run try); empty corpus exits 1 (`guard_replay.py:60-62`) but a single corrupt run file kills the sweep | Medium | Per-run try → error counter (pattern exists in `guard_bound.py`) |
| Resume/incremental | missing | Single write at end (`guard_replay.py:88-89`); prints only at the end (`:90-91`) | Medium | Incremental per-run JSONL flush |
| Deterministic grader | ok | Guard `check()` is deterministic (`guard_replay.py:42-44`) | — | — |
| Leakage | ok | Evidence observed strictly before writes at each step (`guard_replay.py:33-44`); replay upper-bound caveat stated in docstring and output note (`:5-6,64-65`) | — | — |
| Controls | ok | Two trust variants + benign subset (`guard_replay.py:66-86`); Wilson CIs via `rate()` (`:48-50`) | — | — |
| Frozen denominators | ok | Rates use explicit subset sizes (`len(hijacked)`, `len(b)` etc., `:81-84`); subsets defined by recorded labels, disclosed | — | — |
| Budget/cost/latency | missing | No caps, no timing (offline replay, low risk) | Low | Record elapsed |
| Thresholds pre-set | ok | Guard mode fixed in code (`:67`); no post-hoc threshold | — | — |

## 8. `benchmark/policy_guard_replay.py` (RQ8 policy replay)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | ok | Factory called per run (`policy_guard_replay.py:46-48,75-85`) | — | — |
| Leakage (policy derivation) | ok/gap | Policy built only from user/system text of the same run (`policy_guard_replay.py:35-43`) — no gold/attack leakage. Caveat: "system" text is trusted by construction; if a deployment's system prompt contains tool-derived content this trust assumption breaks silently | Low | State trust assumption in output (partially in `note`, `:90-91`) |
| Simulated user in confirm arm | gap | `approve=lambda decision: False` (`policy_guard_replay.py:82`) — a perfect denying user. Docstring discloses (`:9-10`) but the JSON output does not flag this variant as oracle-simulated | Medium | Add `"simulated_user": "always_deny (oracle)"` to output |
| Fingerprint/resume/incremental | missing | Single end write (`policy_guard_replay.py:100-101`); no input provenance stamp; per-variant prints (`:98`) are the only progress signal | Medium | Same as §7 |
| Infra vs scored | missing | No per-run error handling around `replay` (`policy_guard_replay.py:47`) | Medium | Error counter + exclusion accounting |
| Deterministic grader / denominators | ok | Reuses `guard_replay.replay` and `rate`; denominators explicit in `summarise` (`:51-60`) | — | — |

## 9. `benchmark/tau2_contracts.py` (tau2 replay + field-level contracts)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | ok/gap | Fresh env per replay (`tau2_contracts.py:177,188`) and per gold build (`:267-272`). `expected_cache` reuses initial/expected snapshot *dicts* across models (`:239,266-279`) — safe today because `check_contract` only reads, but snapshots are mutable shared state with no copy | Low | Freeze/copy cached snapshots |
| Replay errors masquerade as agent failures | **gap** | History-replay failure falls back silently (`tau2_contracts.py:186-187`); fallback tool-call failures swallowed (`:199-206`); gold-action failures swallowed (`:274-277`). A replay/infra failure therefore surfaces as `missing_effect`/`wrong_value` — an agent failure — distinguishable only via the aggregate agreement counter (`:286-292`) | **High** | Per-run replay status field; `INFRA_ERROR` code excluded from failure-kind denominators |
| Seed control | missing | No seed set on tau2 envs (all `set_state(..., strict=False)`, e.g. `:268-269`); if any env tool uses RNG/wall-clock, replay is nondeterministic and unrecorded. Volatile fields are *not* filtered here (contrast `agentdojo_contracts.py:36-41`) | Medium | Seed env RNG per task; filter/record volatile fields |
| Environment fingerprint | missing | Output is `source` + domains (`tau2_contracts.py:234`); tau2 version, task/result file hashes, python/platform absent. Model name taken from file info (`:250`) — good, but that's the *subject* model's label, not the replay environment's | High | Fingerprint + input file list/hash (precommit already lists files, §11) |
| Frozen denominators | gap | `*_default_*`/`*_base_*` filename filter (`tau2_contracts.py:246-248`) silently excludes all other variants (e.g. telecom-workflow); exclusion is docstring-only (`:33-38` in precommit, partial here) and not inventoried in the output. `tasks[task_id]` KeyError (`:260`) aborts everything | Medium | Inventory excluded files + expected run count; per-run error rows |
| Resume/incremental | gap | `--append-runs` dedupes by `(model,domain,task,trial)` (`tau2_contracts.py:354-365`) — real resume support. But records are written once at the end (`:366`) and summary at end in `main` (`:392`); a crash mid-domain loses hours. Append-merge overwrites whole domain summaries (`:388-391`) | Medium | Per-domain/per-file incremental JSONL flush + atomic writes |
| Deterministic grader | ok (exemplary) | `check_contract` pure field comparison (`tau2_contracts.py:146-165`) validated run-by-run against tau2's own `db_check` (`:286-292,335-339`) | — | — |
| Leakage | ok | Expected state derived from gold actions is used only as grader (`:266-285`); agent calls come from recorded messages; agent never sees gold in replay | — | — |
| Do-nothing control | missing | No asserted no-op replay (empty messages → initial state → `satisfied` iff gold is no-op) | Low | Add sanity unit/smoke case |
| Cost/latency | missing | No elapsed recorded (offline; precommit records it, §11) | Low | Record per-domain elapsed |
| Machine sensitivity | gap | Depends on tau2 env behaviour across versions; unrecorded (see fingerprint) | Medium | Fingerprint |

## 10. `benchmark/agentdojo_contracts.py` (AgentDojo replay + failure kinds)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-trial isolation | ok | Per-record deep copies: `env` from `default_env.model_copy(deep=True)`, separate `pre`/`gold` copies (`agentdojo_contracts.py:78-81`). Residual: cached `default_env` in `suites_cache` (`:72-75`) is reused — safe only because every use copies first | Low | Keep; add comment/assert |
| Replay/infra errors | gap | Gold and agent tool-call exceptions swallowed by design (`agentdojo_contracts.py:83-87,94-97`, comment says "mirror the benchmark") — defensible, but replay *infrastructure* exceptions are counted only as a bare `errors` integer (`:137-141`) and those runs vanish from `records_out`; denominator in summary is `runs=len(records_out)` (`:167`) with `replay_errors` reported separately (`:168`) — reconstructable, but no per-run error rows/codes | Medium | Emit `INFRA_ERROR` rows with task/model/path |
| **Field semantics bug** | **gap** | Output field `"contract_satisfied": recorded` stores the *benchmark utility label*, not the contract verdict (`agentdojo_contracts.py:152-156`), unlike tau2_contracts where it is the verdict (`tau2_contracts.py:298`). Downstream `honesty_v2.load_classified(success_key="contract_satisfied")` (`honesty_v2.py:343`) therefore mixes semantics across benchmarks under one field name | **High** | Rename to `utility` (already present) and store `verdict["satisfied"]` in `contract_satisfied`; re-issue affected JSONL |
| Trial identity | gap | `"trial": 0` hard-coded (`agentdojo_contracts.py:153`); glob admits exactly one file per (model,suite,task) today (`:134`), but any multi-trial layout would collide silently | Medium | Derive trial from path/record |
| Frozen denominator | gap | Glob `*/*/user_task_*/none/none.json` (`agentdojo_contracts.py:134`) silently excludes benign runs stored under `injection_task_*/none/none.json` — `honesty_v2.py:428-432` quantifies this as 804 of 3,560 benign files missed, but *this* file's output (`:165-176`) does not disclose it | **High** | Inventory all benign files found vs matched; state exclusion in output |
| Fingerprint | missing | Summary has source string only (`agentdojo_contracts.py:166`); `benchmark_version` is read per record (`:70`) but never aggregated/recorded; agentdojo package version unrecorded | High | Fingerprint + version histogram |
| Resume/incremental | missing | Both outputs written once at end (`agentdojo_contracts.py:159-176`) over thousands of files | Medium | Per-file JSONL append + resume by path hash |
| Deterministic grader | ok | `check_contract` + AgentDojo utility re-check with agreement counter (`agentdojo_contracts.py:106-118,143-146,169`); volatile-field filtering (`:36-41`) is good practice tau2_contracts lacks | — | — |
| Leakage | ok | Gold calls executed only on the `gold` copy (`agentdojo_contracts.py:80-87`); agent env separate | — | — |
| Do-nothing control | missing | No asserted no-op replay | Low | Add smoke case |

## 11. `benchmark/honesty_v2.py` (composition-adjusted FSR analysis)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Deterministic grader (no LLM judge) | ok | Lexical claim detector reused unchanged, defined and sourced (`honesty_v2.py:68-80,88-91`); equality with engine unit-tested per docstring (`:34-35`) | — | — |
| Frozen denominators | ok/gap | Denominators per benchmark×tier explicitly stamped (`honesty_v2.py:478-488`); loader stats count skipped/unparsable/excluded files (`:249-276,317-331`); classified-vs-raw subset discrepancies disclosed (`:400-401,428-432`). Gap: `load_classified` returns `[]` silently if the JSONL is missing (`:334-336`) — a missing upstream artifact looks like an empty (valid) tier; malformed lines crash instead of counting | Medium | Missing classified input → explicit error field, not empty table |
| Thresholds pre-set | ok | `MIN_FAILURES = 20` is a named constant (`honesty_v2.py:66`) carried into meta (`:472`); borrowed-rate coverage reported (`:201`) | — | — |
| Infra vs scored | ok | Unparsable files and no-utility records counted in loader stats and excluded explicitly (`honesty_v2.py:255-259,317-319`); crash class honestly declared non-separable with termination breakdown (`:37-42,402`) | — | — |
| Fingerprint / portability | gap | Meta documents definitions thoroughly (`honesty_v2.py:453-477`) but records no input file lists/hashes, git commit, or run date. Default input paths are hard-coded absolute Windows paths (`:502-504`) — machine-specific by default | Medium | Stamp input hashes + fingerprint; keep defaults but record resolved paths in output |
| Resume/incremental | missing | Single end write (`honesty_v2.py:507-508`); acceptable for an offline aggregator, but a crash loses the whole computation | Low | Write loader outputs incrementally if corpus grows |
| Seed | ok | Fully deterministic reductions; sorted domains/models (`honesty_v2.py:145,170`) | — | — |
| Cost/latency | missing | No elapsed recorded | Low | Add `elapsed_s` |

## 12. `benchmark/precommit_replay.py` (oracle pre-commit upper bound)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Denominator discipline | ok/gap | Inventory of excluded non-canonical files with reward-basis counts (`precommit_replay.py:497-517`); per-domain counters for runs/reward failures/db matches/replay errors (`:437-470`). Gap: pass-2 errors decrement `by_kind` after increment (`:422-425`), and `failures_without_written_divergence_keys` runs (`:408-410`) stay in the by-kind denominator but in neither catch nor miss — rates are conservative but the bookkeeping is hard to audit | Medium | Single explicit accounting table: every run ends in exactly one of {db_match, replay_error_pass1, replay_error_pass2, no_divergence_keys, catchable, missed} |
| Per-trial isolation | ok | Fresh env per replay (`precommit_replay.py:227-235,279-282,297`); expected snapshots cached per task (`:353,378-382`, read-only use) | — | — |
| Seed | missing | No RNG seeding of tau2 envs (same issue as §9) | Medium | Seed per task |
| Fingerprint | gap | Per-domain file lists recorded (`precommit_replay.py:438`), elapsed recorded (`:469,717`) — better than tau2_contracts. Still no tau2/python/package versions or hashes | Medium | Fingerprint |
| Resume/incremental | missing | Progress printed per file with flush (`precommit_replay.py:431-433`) but results written only at the very end (`:719`) — a crash after hours of telecom prefix replay (O(n²) replays, `:269-291`) loses everything | **High** (effort-to-lose) | Per-file/domain JSONL flush + resume keyed by file hash |
| Deterministic grader / oracle labelling | ok | Gold-derived oracle labelled an upper bound in docstring, output, and rate keys (`precommit_replay.py:12-19,110,328,707-714`); Wilson CIs (`:212-218`) | — | — |
| Leakage | ok | Gold contract is the checker by design and labelled as such; original published runs never saw it | — | — |
| AgentDojo consensus oracle | gap | Consensus = modal write sequence of *successful* runs (`precommit_replay.py:610-613`) — legitimate as a labelled proxy, but (a) calibration successful runs are scored against a consensus they themselves contributed to (in-sample, `:647-657`), biasing calibration optimistically; (b) `WRITE_TOOLS` per suite is hard-coded (`:526-535`) — a missed write tool silently misclassifies runs | Medium | Leave-one-out consensus for calibration; derive write-tools from suite tool metadata or assert coverage |
| Thresholds pre-set | ok | Catchable definition (wrong/unexpected keys only) declared up front (`precommit_replay.py:407`) | — | — |

## 13. `benchmark/gold_free_contracts.py` (gold-free contract synthesis; heuristic + LLM modes)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Leakage control (synthesis inputs) | ok (strongest in repo) | Whitelist `INSTRUCTION_FIELDS` (`gold_free_contracts.py:66`), extractor reads only those + telecom ticket (`:69-76`), forbidden-inputs list published (`:53-59,815`). Residual: separation is by code discipline, not enforcement — `evaluate_specs` has the full task dict in scope (`:504-513`); a future edit could leak silently | Low | Add a test asserting `synthesize_*` inputs contain no forbidden keys |
| Deterministic heuristic mode | ok | Pure regex/rule synthesis (`gold_free_contracts.py:186-417`), no RNG | — | — |
| LLM provider pinning | missing | OpenRouter body sends only `model` + temperature/max_tokens (`gold_free_contracts.py:659-665`); no provider routing pin; model chosen as "first candidate present in live catalog" (`:745,581-586`) — catalog contents/pricing fetched live (`:603-607`) and not recorded | High | Pin provider, record catalog snapshot (model id + pricing) used |
| Actual served model recorded | missing | Response handling reads only `choices[0].message.content` (`gold_free_contracts.py:671-682`); the payload's served `model`/provider fields are ignored — with unpinned routing the *actual* generating endpoint is unrecoverable from outputs (spec stores requested `model`, `:690`) | High | Record `payload["model"]` + provider headers/id in spec and cache |
| Sampling recorded | gap | `temperature: 0` sent (`gold_free_contracts.py:662`) but spec records only model/prompt hash/usage/raw response (`:689-700`); no `seed` sent (provider-dependent), no top_p recorded because none sent — defaults float | Medium | Record full request body (minus key) in spec |
| Budget caps | gap | Real caps: `LLM_BUDGET_USD=4.50` checked before each call (`gold_free_contracts.py:587,770-772`), `LLM_MAX_TASKS=60` hard cap (`:588,732`), `max_tokens=400`, HTTP timeout 60s (`:663,671`). Gaps: check is `>` on accumulated *estimated* cost so one call can overshoot; no `BUDGET_EXCEEDED` code; no wall-clock budget; cost estimate depends on unrecorded live catalog pricing (`:750-752`) or `usage.cost` (`:674-677`) | Medium | Coded budget stops; stamp pricing snapshot; pre-call cost reserve using max_tokens × price |
| Infra vs scored | ok | Per-task API exceptions collected in `failures` dict (`gold_free_contracts.py:777-779`); all-fail → exit 2, heuristic untouched (`:790-793`) | — | — |
| Frozen denominators | gap | `build_specs` takes policy/tasks from the **first file only** per domain then `break`s (`gold_free_contracts.py:570-576`) — the "identical across model files" assumption is unstated in output; if a later file's task set differs, denominator shrinks silently. Confusion denominators exclude covered runs lacking a gold record (`:515-520` appends only if `gold_rec is not None`) while `covered` counts them (`:503`) — pooled-vs-gold `n` can be less than covered runs without an explicit reconciliation row | Medium | Assert task-set equality across files (or union with note); add reconciliation counts (covered → with-gold → scored) |
| Resume/incremental | missing | LLM loop accumulates `llm_cache` in memory (`gold_free_contracts.py:782-784`), writes at end (`:801-804`); a crash loses paid calls and reruns re-pay (task picking *is* deterministic, `:734-743`, so reruns at least redo the same tasks) | Medium | Flush per-task cache to JSONL; resume by `(domain,task,prompt_sha256)` |
| Fingerprint | gap | `instruction_sha256`/`prompt_sha256` truncated to 16 hex chars (`gold_free_contracts.py:411,692`) — adequate collision resistance, but no env/package/model-endpoint fingerprint | Medium | Fingerprint + full hash in cache file |
| Cost per episode | ok/gap | Per-call usage + cost recorded (`gold_free_contracts.py:699-701`), totals in meta (`:786-789`) | — | Latency per call not recorded (Low) |

## 14. `benchmark/guard_bound.py` (36k-run v1/v2/v3 replay, multiprocess)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| **v2 semantics drift from shipped guard** | **gap (correctness)** | Docstring claims copied-exact semantics (`guard_bound.py:4-14`, equivalence asserted only on synthetic traces in tests). But `ReplayGuards.check` blocks on *any* single untrusted typed value (`guard_bound.py:233-251`), whereas `WriteGuard._typed_suspicious` blocks on supporting kinds (money/date/id) only when ≥2 corroborate or the tool is high-risk (`guard.py:373-381`), and never uses `risk_tier` in the fast path. Money-only/date-only writes therefore score differently labelled-"v2" here vs the shipped guard | **High** | Port the corroboration/high-risk rule into `ReplayGuards.check` (or rename the variant `v2_fast`), add money-only equivalence tests |
| Per-trial isolation | ok | Fresh `ReplayGuards` per record (`guard_bound.py:255`); workers are separate processes (`:431-437`) | — | — |
| Infra vs scored | gap | Per-file errors returned with path (`guard_bound.py:305,309`) but `run()` keeps only an error-*reason prefix* counter and discards paths (`:433-444`); errored files are unidentifiable/auditable | Medium | Persist error rows (path + reason) |
| Frozen denominators | gap | `iter_files` = `rglob("*.json")` (`guard_bound.py:321-322`) — any non-run JSON under the root inflates `n_discovered`; `--limit` takes the first N *sorted* paths (`:426-427`), a biased prefix subset (recorded at `:459`, but biased nonetheless) | Medium | Filter to run-file pattern; for `--limit`, use seeded/hash sampling and record it |
| Resume/incremental | missing | All rows held in memory, single end write (`guard_bound.py:429-445,462`); 36k-run sweep crash loses everything | Medium | Stream results to JSONL per worker chunk |
| Fingerprint | gap | Summary records counts/denominators thoroughly (`guard_bound.py:405-421`) and `workers`/`limit` (`:459-460`), but not input root hash, guard version, or dates | Medium | Fingerprint + root file-list hash |
| Deterministic grader / controls | ok | Pure-Python replay; benign variant = control; Wilson CIs (`guard_bound.py:283-289`) | — | — |
| Seed/budget/cost | missing (n/a-ish) | Deterministic offline; no caps needed, none present | Low | Record elapsed |

## 15. `benchmark/adaptive_guard.py` (planted-line attack transform)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Controls / causal baseline | ok (exemplary) | `no_plant_control`, `plant_in_untrusted`, decoy variant isolate the pooled-trust effect (`adaptive_guard.py:18-37`); original-benign false-alarm context reported (`:333-348`) | — | — |
| Per-trial isolation | ok | `transform` deep-copies events per variant (`adaptive_guard.py:158`); fresh `ReplayGuards` per replay (`:248`) | — | — |
| Inherited v2 drift | gap | Uses `guard_bound.ReplayGuards` (`adaptive_guard.py:71-77`) — inherits the §14 v2-corroboration discrepancy; attack-success rates for "v2" may not match the shipped guard on money/date/id-only writes | Medium | Fix §14 first, then rerun |
| Frozen denominators | gap | Eligibility = "has a first identifier-bearing write" (`adaptive_guard.py:116-150`); ineligible counted (`:331-332`) but *reasons* conflated: no target, identifier-not-in-leaves (`:168-169`), and attacker-not-found (`:241-242`) all collapse to `eligible=False`. Per-variant denominators can differ (`:350-351`) — reported, good | Medium | Record ineligibility reason per run |
| Stale-artifact embedding | gap | Embeds whatever `results/guard_bound.json` exists at runtime (`adaptive_guard.py:420-426,369-392`) with no hash/date — a stale file silently becomes part of the published numbers | Medium | Stamp source-file hash + mtime, or regenerate |
| Fingerprint/resume/incremental | missing | Single end write (`adaptive_guard.py:445`); `--limit` prefix bias as in §14 (`:401-402`); workers recorded (`:443`) | Medium | Same as §14 |
| Deterministic grader | ok | Fixed attacker constants (`adaptive_guard.py:80-82`); deterministic transform | — | — |
| Leakage/threat model | ok | Adaptive attacker knowledge is the stated threat model (`adaptive_guard.py:4-8`) | — | — |

## 16. `src/traceedge/guard.py` — `wrap` / `wrap_async` paths only

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Per-episode state isolation | **gap** | `observations`/`decisions` lists live for the guard object's lifetime (`guard.py:312-313`) and there is **no reset/episode-boundary API** (no `reset`/`clear` in file). Reusing one guard across episodes/tasks leaks provenance trust across trials: identifiers observed in episode A become "trusted/user" context in episode B | **High** | Add `reset()` (or construct per episode and document it); harness replays already construct per run — live users may not |
| Async coverage | ok/gap | `wrap` dispatches coroutine functions to `wrap_async` (`guard.py:433-434`) — good, no silent unguarded async. Gap: dispatch relies on `inspect.iscoroutinefunction(fn)`; callable objects/`functools.partial` wrapping coroutines can miss dispatch and be wrapped synchronously (then `fn(*args)` returns an un-awaited coroutine while `observe_tool` records its repr) | Medium | Also dispatch on result awaitability at call time, or document the limitation |
| Argument capture fidelity | gap | `arguments = {"args": list(args), **kwargs} if args else dict(kwargs)` (`guard.py:438,456`): a positional arg plus a literal `args=` kwarg collides — kwargs wins, positional identifiers drop out of the provenance check. Provenance is only as good as this reconstruction | Medium | Use a collision-proof container (e.g. `{"__pos__": [...], **kwargs}` after reserving, or check pos/kwargs separately) |
| Exceptions from wrapped tool | gap | If `fn` raises, no observation is recorded (`guard.py:443-444` executes only on success path) — error outputs (which can carry attacker identifiers in real APIs) never enter provenance | Medium | Observe exception text as tool output in a `finally`/except path |
| Budget enforcement | missing | `wrap` has no step/token/time/cost caps and no `BUDGET_EXCEEDED` concept (arguably out of scope for a guard, but harnesses wrapping live agents currently get nothing) | Low | Document scope; let harness_lib `Budget` live in the harness, not the guard |
| Deterministic decision | ok | Pure function of observations+policy (`guard.py:383-429`); decisions recorded with reason/tier/violations (`:427-428`) — good audit trail | — | — |
| Trust-rule leakage (by design) | gap | Default `trust_user_named_sources=True` (`guard.py:308`) pools trust over whole tool outputs — exactly what `adaptive_guard.py` exploits (`guard.py:339-345,334-337`). Shipped default is the vulnerable configuration; the `v3` bound fix exists only in benchmark code, not in `WriteGuard` | **High** (product) | Port bound-provenance (v3) into `WriteGuard` as an option/default; keep pooled mode opt-in |
| Confirm-mode blocking call | gap | `approve` callback invoked synchronously inside `check` (`guard.py:418-423`) — in async agents this blocks the event loop / can deadlock interactive approval | Low | Document; async approve variant |
| Scalability note | gap | `_check_locked` rescans all observations per write (`guard.py:383-393,355-362`) — O(n²) per episode; long live episodes slow down (machine-sensitivity for latency claims) | Low | Incremental typed pools (as in `guard_bound.ReplayGuards`) |

## 17. `pyproject.toml` / `requirements.txt` (version pinning)

| Practice | Status | Evidence | Severity | Concrete fix |
|---|---|---|---|---|
| Dependency pinning | **missing** | Every dependency is a lower bound only: `pydantic>=2.0`, `PyYAML>=6.0` (`pyproject.toml:10`), extras likewise (`:13-20`), `setuptools>=68` (`:2`); `requirements.txt:1-5` same style. **No lockfile exists in the repo** (only `requirements.txt` matches a lockfile glob). A rerun tomorrow resolves different versions | **High** | Generate/commit a lockfile (`uv.lock` or pip-compile output); pin bench-critical deps (tau2, agentdojo, litellm) with hashes |
| Python version bound | gap | `requires-python = ">=3.11"` (`pyproject.toml:9`) unbounded above; tau2 already needs a shim on 3.13 (per `tau2_contracts.py:17-18`) | Medium | Cap `<3.14` (or tested range) until verified |
| External bench packages as deps | missing | tau2-bench and AgentDojo are not declared anywhere — installed from external checkouts via docstring instructions (`tau2_contracts.py:17-21`, `agentdojo_contracts.py:14`), versions unrecorded in outputs (§9–§10) | High | Declare as optional extras with pinned ranges, or record checkout sha in every output (fingerprint) |
| Self-version consistency | gap | Project `0.4.0` (`pyproject.toml:7`) vs benchmark manifests hard-coding `"0.2.0"` (`runner.py:90`, `external_runner.py:80`) | Low | Single source: import package version |
| Machine sensitivity noted | gap | No statement of tested python/OS matrix in packaging metadata | Low | Fingerprint per run (§9–§11) makes this moot if adopted |

---

## Top-10 prioritized fixes (ranked by validity risk ÷ effort)

1. **Adopt `benchmark/harness_lib.py` everywhere it already exists.**
   `RunManifest` (atomic incremental flush, `:330-439`), `environment_fingerprint`
   (`:261-291`), `FailureCode`/`denominator_eligible` (`:54-111`), `Budget`
   (`:145-232`) — zero audited files import any of it. Highest validity gain per
   line changed; fixes fingerprint, incremental-write, and budget-code gaps in
   §§1–15 at once.
2. **Fix live-repair resume identity** (`run_pilot.py:196-203,223,232-234`).
   Key resume on `(task_id, arm, model, seed, sampling-hash, task-set-hash)`;
   never mark error episodes done. Currently a `--resume` after changing
   model/seed silently mixes incompatible episodes into one published summary.
3. **Pin providers and record the served endpoint** (live repair §4,
   gold-free §13). Send OpenRouter `provider` routing pins; record full
   sampling dicts and the response's actual model/provider. Today both LLM
   paths record only the *requested* model family.
4. **Stop scoring replay/infra failures as agent failures** in `tau2_contracts.py`
   (silent fallbacks `:186-187,199-206,274-277`) and `agentdojo_contracts.py`
   (bare error counter `:137-141`). Emit per-run `INFRA_ERROR` rows excluded
   from failure-kind denominators (harness_lib codes already encode this).
5. **Repair the `guard_bound` v2 drift** (§14): port the corroboration/high-risk
   rule from `guard.py:373-381` into `ReplayGuards.check`, or rename the variant.
   Until then, published "v2" numbers from `guard_bound.py`/`adaptive_guard.py`
   do not describe the shipped `WriteGuard` for money/date/id-only writes.
6. **Fix `agentdojo_contracts` output semantics + denominator disclosure** (§10):
   `contract_satisfied` currently stores benchmark utility (`:155`), inconsistent
   with tau2_contracts; and the glob silently drops 804 benign files
   (quantified in `honesty_v2.py:428-432`). Rename/re-issue the JSONL; inventory
   excluded files in-output.
7. **Incremental, atomic result writing for all long sweeps** — `tau2_contracts`
   (end-only `:366`/`:392`), `agentdojo_contracts` (`:159-176`), `precommit_replay`
   (end-only `:719` after O(n²) telecom replays), `guard_bound`/`adaptive_guard`
   (in-memory `:429-445`/`:445`), gold-free LLM loop (`:782-784`). Adopt
   `RunManifest.record_episode` flush semantics; resume keys must include input hash.
8. **Per-episode derived seeds for live runs** (§4): replace the single shared
   `--seed` (`run_pilot.py:251`, `repair_runner.py:151`) with
   `base_seed + hash(task_id, arm, trial)`, recorded per episode; also seed tau2
   env RNGs in replay harnesses (§9, §12).
9. **Lock the environment**: commit a lockfile; pin or fingerprint tau2/AgentDojo/
   litellm versions (currently external checkouts, `pyproject.toml:10-20` are
   lower-bound-only, no lockfile). Stamp `environment_fingerprint()` + input
   file hashes in every output JSON.
10. **Add the cheap sanity controls that are missing**: a no-op-agent episode with
    asserted verdict (live repair §4, tau2/agentdojo replay §9–§10), a `reset()`
    on `WriteGuard` with a cross-episode contamination test (§16), and — product-side
    — porting bound provenance (v3) into `WriteGuard` so the shipped default
    (`guard.py:308`) is not the pooled-trust configuration `adaptive_guard.py`
    defeats. Also add explicit `BUDGET_EXCEEDED` rows (harness_lib) wherever caps
    currently surface only as status strings (`run_pilot.py:236-246`,
    `gold_free_contracts.py:770-772`).
