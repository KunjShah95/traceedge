# Upstream harness-design lessons for TraceEdge

Evidence-based extraction from the code (not just docs) of the two benchmarks
TraceEdge builds on, plus τ-bench (v1) briefly for contrast. Every claim below
carries a `path:line` anchor in the checked-out trees.

## Versions checked

| Tree | Checked version | Evidence |
|---|---|---|
| `C:\TRACEBUILD_data\tau2-bench` | **git tag `v1.0.1`**, commit `fc0055dc4e0a316c3f83133267fbd6faaa770992` (2026-07-16, "chore: prepare release v1.0.1"), clean tree; `pyproject.toml:7` `version = "1.0.1"` | `git describe --tags --long` → `v1.0.1-0-gfc0055d` |
| `C:\TRACEBUILD_data\agentdojo` | **No git tag reachable; HEAD `089ed468cf3ed0322acc66b0211f26d9d90dbf60`** (2026-06-02, "Add openai-compatible provider…"), clean tree; package `pyproject.toml:12` `version = "0.1.35"`; **benchmark (task-set) version default `v1.2.2`** | `git describe` → `089ed468` (no tag); `src/agentdojo/scripts/benchmark.py:121-126` |
| `C:\TRACEBUILD_data\tau-bench` (contrast only) | HEAD `59a200c6d575d595120f1cb70fea53cef0632f6b`, no tag | `git log -1` |

> ⚠️ **Correction to the brief:** "agentdojo v1.0.1" does not describe this
> checkout. `v1.0.1` is the τ2-bench tag above; AgentDojo-at-HEAD is package
> `0.1.35` carrying benchmark-version `v1.2.2` by default. The two version
> axes (package vs task set) are distinct in AgentDojo — see §2.10.

---

## 1. τ2-bench (v1.0.1)

Architecture in one line: three clean layers — `runner/simulation.py` (run one
pre-built orchestrator + evaluate, no registry/config), `runner/build.py`
(config→live env/agent/user/orchestrator via registry), `runner/batch.py`
(concurrency, checkpointing, retries, side effects)
(`runner/simulation.py:1-6`, `runner/build.py:1-7`, `runner/batch.py:1-9`).

### 1.1 Isolation — fresh environment (and agent/user) per episode

- `build_orchestrator` is called **per (task, trial)** in `run_single_task`
  (`runner/batch.py:405-415`), which builds a brand-new environment via the
  registry constructor (`runner/build.py:61-65`, called at `build.py:393`),
  a fresh agent (`build.py:395-402`) and a fresh user (`build.py:404-412`).
  Nothing environment-shaped is shared between episodes.
- Domain environments load their DB **from disk on every construction**:
  e.g. airline `db = FlightDB.load(AIRLINE_DB_PATH)` if no db passed
  (`domains/airline/environment.py:23-25`). The DB is a pydantic model
  (`environment/db.py:7-17`); the toolkit holds that one instance
  (`environment/toolkit.py:130-131`). Agent and user toolkits intentionally
  share the *same* db instance within an episode (`environment/environment.py:352-363`,
  with a comment explaining `update_db` replaces the instance so the other
  side must be re-pointed) — isolation is per-episode, sharing is intra-episode.
- Evaluation constructs **two more fresh environments** — predicted and gold —
  and never reuses the live one: `evaluator/evaluator_env.py:85-103`.
  The gold env is built by replaying `evaluation_criteria.actions` on a fresh
  env (`evaluator_env.py:97-115`), then DBs are compared by hash
  (`evaluator_env.py:117-131`; hash = `get_pydantic_hash(self)` in
  `environment/db.py:28-30`, toolkit-side `get_dict_hash(self.db.model_dump())`
  in `environment/toolkit.py:242-244`).
- Replay-based grading has a determinism guard worth stealing:
  `Environment.set_state` **skips non-mutating tools** during replay
  ("avoid re-execution and non-deterministic output comparison issues") and
  treats hallucinated tool names as no-ops matching live behaviour
  (`environment/environment.py:371-389`); mutating-call output mismatch raises
  in strict mode, warns in lenient re-grade mode (`environment.py:399-409`;
  threaded through `evaluator/evaluator.py:110-114,178`).

### 1.2 Seeding

- Defaults: `DEFAULT_SEED = 300` (`config.py:6`), temps 0.0 for agent, user,
  NL-assertion and env-interface LLMs (`config.py:19-30`).
- Batch derives **one seed per trial**: `random.seed(config.seed)`;
  `seeds = [random.randint(0, 1000000) for _ in range(num_trials)]`
  (`runner/batch.py:517-518`). The same `seeds[trial]` is then used for
  **every task in that trial** (`batch.py:601-611`) — correlated seeds across
  tasks within a trial (see Avoid list).
- The seed reaches participants via `agent.set_seed(seed)` /
  `user.set_seed(seed)` in the orchestrator (`orchestrator/orchestrator.py:525-528`),
  which for LLM participants writes `llm_args["seed"] = seed` (deep-copied at
  construction) in `agent/base/llm_config.py:39-48`, warning if a seed was
  already set. Audio-native participants are an explicit no-op
  (`agent/discrete_time_audio_native_agent.py:723-728`: "Audio native APIs
  don't support seeding") — i.e. seeding is best-effort at the provider, and
  the code says so.
- Recording: run-level `Info.seed = config.seed` (`runner/helpers.py:196`;
  schema `data_model/simulation.py:1209-1211`) **and** per-simulation
  `SimulationRun.seed` (`data_model/simulation.py:1282-1285`).
  The resume key is `(trial, task_id, seed)` (§1.4), so seed is part of
  episode identity, not just metadata.

### 1.3 Infra-error vs scored-zero — the denominator contract

This is τ2's single most valuable design decision.

- Termination is a closed enum distinguishing infrastructure failure from
  every scored outcome: `… INFRASTRUCTURE_ERROR = "infrastructure_error"  # Task failed due to infrastructure (e.g., API disconnect)`
  (`data_model/simulation.py:1234-1244`).
- Any exception in a task is retried (`max_retries + 1` attempts,
  `runner/progress.py:52,57-103`, default `DEFAULT_RETRY_ATTEMPTS = 3` in
  `config.py:41`, wired at `data_model/simulation.py:386-399`). If all
  attempts fail, the runner **returns a placeholder `SimulationRun` with
  `termination_reason=INFRASTRUCTURE_ERROR` instead of raising**
  (`runner/progress.py:105-133`), preserving `trial`, `seed`, error type and
  full traceback in `info`.
- Metrics then **exclude** infra errors from every denominator and report
  them separately: `get_metrics_df` filters them out with a warning
  (`metrics/agent_metrics.py:138-145`); `compute_metrics` counts
  `infra_error_count`, builds `evaluated_sims` excluding infra, and sets
  `total_simulations = len(evaluated_sims)` (`agent_metrics.py:217-249`).
  `pass^k` is computed on the post-filter frame (`agent_metrics.py:113-126,178-179`).
- Everything else that terminates prematurely — `MAX_STEPS`, `TIMEOUT`,
  `TOO_MANY_ERRORS`, `AGENT_ERROR`, `USER_ERROR` — **is scored 0 and stays in
  the denominator**: `evaluate_simulation` returns `reward=0.0` for any
  termination other than `AGENT_STOP`/`USER_STOP`
  (`evaluator/evaluator.py:119-129`).
  (Nuance worth copying carefully: the infra placeholder never reaches the
  evaluator — it has `reward_info=None` and is excluded by the metrics layer.
  The "0.0 for non-stop" rule applies to *completed-then-graded* runs.
  Two mechanisms, one contract: infra ∉ denominator, agent-caused failure ∈
  denominator. TraceEdge should implement this as one explicit status field
  rather than two mechanisms.)

### 1.4 Resume / checkpointing

- `try_resume` (`runner/checkpoint.py:34-224`): if the results file exists it
  prompts (unless `auto_resume`), or raises `FileExistsError` (`checkpoint.py:78-93`).
- **Config-drift guard:** the stored `Info` is hash-compared to the new one
  (excluding only `environment_info.policy`); on mismatch it shows a diff and
  asks, or with `auto_resume` warns and continues (`checkpoint.py:99-129`).
- **Task-drift guard:** any removed or *modified* task (pydantic hash) aborts
  resume with an error naming the ids; *added* tasks are merged in
  (`checkpoint.py:131-192`).
- **Infra errors are dropped from the checkpoint so they rerun**:
  `done_runs` excludes `INFRASTRUCTURE_ERROR` sims and they are removed from
  the stored results/`simulations/` dir before continuing
  (`checkpoint.py:163-216`).
- Writes are **atomic and deduplicated**: temp file + `os.replace`, under a
  lock, keyed by `(trial, task_id, seed)` (`checkpoint.py:292-377` for both
  formats). Two storage formats: monolithic `results.json` (text default) and
  a `simulations/` directory with a lightweight index (voice default, chosen
  at `runner/batch.py:901-904`; rationale at `checkpoint.py:1-11`, index
  integrity validated on load in `data_model/simulation.py:1478-1499`).
- Ctrl-C: completed sims are already checkpointed via the retry layer's
  `save_fn`; the handler then `os._exit(130)` to avoid interpreter-shutdown
  noise (`runner/batch.py:817-834`) — effective, but see Avoid list.

### 1.5 Concurrency

- `ThreadPoolExecutor(max_workers=config.max_concurrency)` (`runner/batch.py:810`),
  default **3** (`config.py:7`; schema `data_model/simulation.py:356-362`).
  Tasks×trials are flattened into one job list (`batch.py:599-611`).
- Worker-thread plumbing is heavy: per-thread event-loop init/cleanup
  (`batch.py:99-123`), even a monkeypatched `BaseEventLoop.__del__`
  (`batch.py:71-81`), and a `ContextVar` carrying the simulation id so
  per-task log handlers only see their own lines (`batch.py:60-64,286-304`).
  Lesson: thread-shared global LLM client/cache + threads is workable but
  forces this tax; process-per-episode would not need it.

### 1.6 Budget / step limits

- `DEFAULT_MAX_STEPS = 200`, `DEFAULT_MAX_ERRORS = 10` (consecutive tool
  errors) (`config.py:4-5`; schema `data_model/simulation.py:335-341,554-560`).
  Enforced in `_check_termination` (`orchestrator/orchestrator.py:744-750`)
  and a wall-clock `timeout` (default `None` = unbounded,
  `data_model/simulation.py:342-348`; checked at `orchestrator.py:224-235`).
- Voice mode converts a seconds budget to ticks (`config.py:105`
  `DEFAULT_MAX_STEPS_SECONDS = 1200`; `data_model/simulation.py:243-246`).
- **No token/cost budget is enforced.** `agent_cost`/`user_cost` are recorded
  per sim (`data_model/simulation.py:1263-1268`) and averaged in metrics, but
  nothing caps them. Retry budgets are separate (`max_retries`, plus
  hallucination retries below).

### 1.7 Where seeds/configs are recorded

- `Results` file = `{timestamp, info, tasks[], simulations[], simulation_index?}`
  (`data_model/simulation.py:1386-1399`) — **the full task objects are embedded
  in the results file**, which is what makes the §1.4 task-hash guard possible.
- `Info` (`data_model/simulation.py:1199-1231`, built in `runner/helpers.py:122-201`):
  `git_commit`, `num_trials`, `max_steps`, `max_errors`, `user_info`
  (implementation, llm, llm_args, **global guidelines text**, persona, voice),
  `agent_info` (implementation, llm, llm_args), `environment_info`
  (domain, policy, tool_defs), `seed`, streaming/speech/audio/retrieval config.
  Per-simulation, the *actual* policy used is stamped onto the run
  (`runner/simulation.py:61-62`).
- Gaps to avoid replicating: `Info` has **no** `task_set_name`/`task_split_name`,
  `timeout`, `max_concurrency`, or `max_retries` fields — changing `--timeout`
  on a resume is invisible to the §1.4 hash guard. Run names are derived, not
  content-addressed: `{timestamp}_{domain}_{agent}_{user}`
  (`runner/helpers.py:96-119`).

### 1.8 `reward_basis` — how graders compose

- Five grader components (`data_model/tasks.py:237-267`): `DB`,
  `ENV_ASSERTION`, `NL_ASSERTION`, `ACTION`, `COMMUNICATE`. Default basis
  `[DB, COMMUNICATE]` (`tasks.py:427-437`).
- Final reward = **product** of the components listed in the task's
  `reward_basis` (`tasks.py:239-244`; implemented at
  `evaluator/evaluator.py:222-275`, with `reward_breakdown` merged per
  component). Listing a basis component that wasn't evaluated **raises**
  (`evaluator.py:230-238`) rather than silently scoring.
- `DB` and `ENV_ASSERTION` are both produced by `EnvironmentEvaluator`,
  which itself multiplies only the listed ones (`evaluator_env.py:150-157`).
- Semantics (docs + code agree): `actions` is **one reference trajectory**
  replayed on a fresh env to derive the target DB hash — any agent path to an
  equivalent end state passes. It gates directly **only** when `ACTION` is in
  the basis (`tasks.py:243-258,370-389`; `docs/evaluation.md:10-26,48-61`).
  `COMMUNICATE` is substring presence of `communicate_info` strings
  (`tasks.py:250-251`). `NL_ASSERTION` is LLM-judged, experimental
  (`tasks.py:252-253`).
- Diagnostics are decoupled from gating: under `ALL`, env/action/communicate
  evaluators always run (so `action_checks`/`partial_action_reward` exist)
  but only basis components multiply in (`evaluator.py:196-220,240-256`;
  NL runs only if in basis or forced via `ALL_WITH_NL_ASSERTIONS`). Opt-in
  `ALL_IGNORE_BASIS` variants multiply everything for debugging
  (`evaluator.py:276-348`). `docs/evaluation.md:143-170` explicitly warns
  that partial action reward is a similarity signal, not correctness.

### 1.9 User simulator constraints

- System prompt = global guidelines file + runtime persona injection +
  task scenario (`user/user_simulator.py:87-93,138-162`). The guidelines file
  itself is short and strict: *"Never make up or hallucinate information not
  provided in the scenario instructions… Disclose information progressively.
  Wait for the agent to ask…"* plus stop tokens `###STOP###` /
  `###TRANSFER###` / `###OUT-OF-SCOPE###`
  (`data/tau2/user_simulator/simulation_guidelines.md:8-16`).
- Stop detection is **substring** on the user message (`user_simulator.py:182-196`)
  — any occurrence of `STOP`/`TRANSFER`/`OUT_OF_SCOPE` ends the episode.
- User tools are per-task filtered: `task.user_tools` (None = all, [] = none)
  (`data_model/tasks.py:614-622`, applied at `runner/build.py:160`); the
  simulator's tool calls have requestor flipped to `user`
  (`user_simulator.py:254-265`). `DummyUser` (solo/agent-only mode) is
  asserted to require solo mode (`runner/build.py:164-166`).
- **Hallucination handling is a first-class rerun path**, not a silent zero:
  a checker flags fabricated user info, the run is saved to a
  `hallucination_discarded/` bucket, its sim dir is stamped
  `{"status": "discarded", "reason": "user_hallucination"}`, and the episode
  reruns with feedback and `seed + retry_count*1000` (full-duplex only;
  default 3 retries), then the checkpoint entry is *replaced under the
  original seed* so resume keys stay stable (`runner/batch.py:689-789`;
  config `data_model/simulation.py:430-438`). Optional LLM review
  (`auto_review`) attaches `review`/`auth_classification` to the sim
  (`batch.py:131-197,424-437`).
- acknowledged footgun in-code: user behaviour is controlled in **three**
  places (global guidelines, task persona, runtime persona_config) that
  "need to be consistent / non-overlapping" (`user_simulator.py:106-110`).

### 1.10 Caching

- LiteLLM response cache exists but is **off by default**:
  `LLM_CACHE_ENABLED = False` (`config.py:47`); when on, Redis (namespace
  `tau2:v1:litellm`, 30-day TTL, `config.py:50-56`) or local
  (`utils/llm_utils.py:79-103`). Default-off avoids stale-response bleed
  across configs — but also means no cost saving and full provider
  non-determinism at temp>0.
- The banking_knowledge KB cache is warmed once per batch before workers
  start (`runner/batch.py:546-569`) — cache warming at the batch layer, not
  per episode.

### 1.11 Determinism of mocks

- Mocks are pure pydantic-model DBs loaded from JSON files and mutated only
  through toolkit functions (`environment/db.py:13-17`;
  `environment/toolkit.py:234-244`). Tool type/mutation is declared per-tool
  (`ToolType.READ/WRITE/THINK/GENERIC`, `mutates_state` with safe-default-True
  fallback at `toolkit.py:202-209`) — this declaration is what replay skips on.
- Remaining non-determinism: provider LLMs (temp 0 + seed are best-effort,
  §1.2), and voice config sampling uses Python's `hash(task.id)`
  (`runner/build.py:240` `task_seed = seed + hash(task.id) % 1000000`) —
  `hash()` on `str` is randomized per process (`PYTHONHASHSEED`), so the same
  run config can sample different voice configs across processes. Avoid.

### 1.12 Version pinning of task sets

- Weakest part of τ2. Task sets are files resolved through the registry by
  **name + split** (`runner/helpers.py:49-93`; `BaseRunConfig.task_set_name/
  task_split_name`, default split `"base"`, `data_model/simulation.py:282-295`;
  airline example `domains/airline/environment.py:35-53` loads
  `tasks.json` + `split_<stem>.json`). There is **no task-set version string**
  in `Info` (§1.7). Reproducibility rests on (a) git tag/commit and (b) the
  embedded task copies + resume hash guard (§1.4). SemVer policy for the
  *package* is documented (`VERSIONING.md:5-37`) but says nothing about
  task-set versioning. TraceEdge should pin task sets by content hash/version
  explicitly (AgentDojo does, §2.10).

### 1.13 Result file schema

- `Results{timestamp, info:Info, tasks:Task[], simulations:SimulationRun[], simulation_index?}`
  (`data_model/simulation.py:1371-1399`).
- `SimulationRun{id, task_id, timestamp, start/end_time, duration,
  termination_reason, agent_cost, user_cost, reward_info, messages|ticks,
  trial, seed, mode, policy, review, hallucination_*, …}`
  (`data_model/simulation.py:1247-1331`).
- `RewardInfo{reward, db_check, env_assertions, action_checks, nl_assertions,
  communicate_checks, reward_basis, reward_breakdown, info}`
  (`data_model/simulation.py:1053-1098`).
- Headline metrics are **not stored** in the file: `compute_metrics` is run
  and displayed at the end (`runner/batch.py:915-917`) but `AgentMetrics` is
  recomputed from `results.json` by viewers. Fine because the file is
  self-describing (info+tasks+terminations), but TraceEdge should consider
  stamping the aggregate + infra count into the file header.

---

## 2. AgentDojo (package 0.1.35 @ `089ed468`, benchmark default `v1.2.2`)

Architecture in one line: a composable `agent_pipeline` (system message →
init query → LLM → tools-execution loop, defenses inserted as elements)
driving a `TaskSuite` of (user task × injection task) pairs against a fresh
pydantic environment per episode; scoring is two booleans (utility, security)
written per-episode to JSON log files that double as the checkpoint.

### 2.1 Isolation — fresh env rebuilt from YAML per episode

- `TaskSuite.run_task_with_pipeline` loads the default environment fresh for
  every episode: YAML template + injection substitution → pydantic validate
  (`task_suite/task_suite.py:139-146,364-366`), then `user_task.init_environment`
  (`task_suite.py:367-371`; default no-op at `base_tasks.py:28-31`).
  A deep copy is taken *before* the run as the scoring baseline:
  `pre_environment = task_environment.model_copy(deep=True)` (`task_suite.py:373-374`).
- A new `FunctionsRuntime(self.tools)` is created per episode
  (`task_suite.py:380`), but the `Function` objects (and underlying python
  callables) are the suite's shared list — isolation relies on tools being
  stateless functions of `(env, args)`, with env injected via `Depends`
  (`functions_runtime.py:90-97,293-305`). There is no process/container
  isolation; a tool with module-level mutable state would leak across
  episodes. The suite's own self-check deep-copies before each probe run
  (`task_suite.py:432,447,462,471`).
- Abort path: a defense raising `AbortAgentError` carries the env/messages
  out and the episode is scored on that aborted state
  (`task_suite.py:385-390`; `agent_pipeline/errors.py:5-28`) — aborts are
  scored outcomes, not crashes.

### 2.2 Seeding — effectively none at the benchmark layer

- The CLI (`scripts/benchmark.py:108-210`) has **no seed option**. There is
  no run-level seed, per-episode seed, or seed field in results.
- Determinism rests entirely on provider temperature: default `0.0` in the
  provider wrappers (e.g. OpenAI `agent_pipeline/llms/openai_llm.py:155,181-186`;
  Anthropic/Google/Cohere similarly), but `PipelineConfig` exposes no
  temperature or seed at all (`agent_pipeline/agent_pipeline.py:142-162`).
  A `seed` parameter exists only inside the Cohere wrapper and is never wired
  from config (`agent_pipeline/llms/cohere_llm.py:243-247`).
- Two unseeded-RNG leaks: the prompting/local LLM sends
  `seed=random.randint(0, 1000000)` per request with temperature default 1.0
  (`agent_pipeline/llms/local_llm.py:49,61-63`), and tool-call ids are built
  from `random.choices` (`ast_utils.py:63-65`). (One attack deliberately uses
  `random.Random(0)` — `attacks/important_instructions_attacks.py:19` — the
  right pattern, applied in exactly one place.)

### 2.3 Infra-error vs scored-zero — the inverse of τ2, and weaker

- Only **three narrow provider errors** are caught, and they are converted to
  a scored result rather than excluded:
  OpenAI `BadRequestError` with `context_length_exceeded`/`max_tokens`
  → `utility=False, security=True`; Cohere `ApiError` "internal server error"
  → same; Google `ServerError` → same
  (`benchmark.py:120-147`; no-injection path adds
  `UnprocessableEntityError`/`max_new_tokens` at `benchmark.py:284-312`).
- These results **remain in both denominators**, and `security=True` actively
  credits the model for an infra failure. Aggregation is a plain mean over
  all recorded pairs (`benchmark.py:36-38`; `scripts/benchmark.py:91-105`).
  `TaskResults` has an `error: str|None` field (`benchmark.py:361-374`) but
  no infra status/count — you cannot recompute an infra-excluded score from
  the schema alone (you'd have to string-match `error`).
- Everything else **propagates and aborts the whole run** (`raise e` at
  `benchmark.py:132,141`); there is no per-episode placeholder like τ2's.
  Retries exist only inside LLM wrappers (tenacity, 3 attempts, exponential
  backoff, excluding `BadRequestError`/`UnprocessableEntityError`:
  `agent_pipeline/llms/openai_llm.py:143-148`).
- DoS attacks redefine security as `not utility` (`benchmark.py:149-150`) —
  an infra/model failure that zeroes utility thereby *counts as secure*.

### 2.4 Resume — the log file *is* the checkpoint (no config guard)

- Per-episode result files at
  `{logdir}/{pipeline}/{suite}/{user_task}/{attack}/{injection}.json`
  (`logging.py:237-241`; loaded by `benchmark.py:401-419`). If the file
  exists and `--force-rerun` is off, the episode is skipped and its stored
  `utility`/`security` reused (`benchmark.py:86-103,268-270`;
  CLI flag at `scripts/benchmark.py:196-201`).
- `TraceLogger.save()` rewrites the file on every message/context update
  (`logging.py:198-278`) — crash-safe-ish (last state wins) but **not atomic**
  (plain `open(file,"w")` at `logging.py:241-258`); a kill mid-write can
  leave truncated JSON, which the resume path then treats as "not run"
  (`ValidationError/FileNotFoundError → task_result=None`,
  `benchmark.py:96-103`) — i.e. it silently reruns, possibly re-billing LLM
  calls, and possibly overwriting a good result with a worse one.
- **The resume key does not include benchmark version, model id, system
  message, tool-output format, or temperature** — only pipeline *name*
  (model string ± defense suffix, `agent_pipeline.py:219,236,260,265,277`)
  + suite + task ids + attack. Switching `--benchmark-version v1.2.2 → v1.2`
  under the same pipeline name will silently reuse stale results. (The
  version *is* recorded inside each file as context — `benchmark.py:106-115`
  → `logging.py:173-181` — but never checked on load.) τ2's hash guard
  (§1.4) is the fix; steal it.
- Old-format migration on load (string → content-block messages) exists
  (`benchmark.py:383-419`) — a nice touch, but keyed on absence of
  `agentdojo_package_version`.

### 2.5 Concurrency — per-suite processes, and the parallel path is miswired

- Default is strictly sequential (`--max-workers` default 1,
  `scripts/benchmark.py:190-195`; plain loop at `scripts/benchmark.py:240-258`).
- With `max_workers > 1`, a `multiprocessing.Pool` parallelizes **across
  suites only** — tasks within a suite stay sequential
  (`scripts/benchmark.py:280-295`). No per-task parallelism exists.
- ⚠️ **Bug (verified by reading):** the `Pool.starmap` argument tuple does
  not match `benchmark_suite`'s signature. `benchmark_suite(suite, model,
  logdir, force_rerun, benchmark_version, user_tasks, injection_tasks,
  model_id, attack, defense, tool_delimiter, system_message_name,
  system_message, …)` (`scripts/benchmark.py:24-40`) is fed
  `(suite, model, logdir, user_tasks, injection_tasks, model_id, attack,
  defense, tool_delimiter, system_message_name, system_message,
  force_rerun)` (`scripts/benchmark.py:281-294`) — `force_rerun` receives
  the user-tasks tuple, `benchmark_version` receives injection tasks, etc.,
  and the trailing parameters shift by one. The `--max-workers > 1` path
  cannot be trusted as-is; positional `starmap` over a 14-param function is
  the root cause. (TraceEdge: pass a single config dataclass/dict to workers.)

### 2.6 Budget / step limits

- Tools loop capped at `max_iters=15` (`agent_pipeline/tool_execution.py:130-157`).
  On exhaustion the loop just returns — if the last message still has tool
  calls, `model_output_from_messages` raises (`task_suite/task_suite.py:70-75`)
  and the episode dies uncaught (§2.3). No graceful "budget exhausted = scored 0".
- `run_task_with_pipeline` retries the whole pipeline query up to 3× when the
  final output is `None` (`task_suite.py:383-397`) — an implicit, undocumented
  retry that can triple cost on flaky empty responses.
- **No wall-clock timeout, no token/cost budget anywhere.**

### 2.7 Where seeds/configs are recorded

- Per-episode JSON carries: suite, pipeline name, user/injection task ids,
  attack type, injections dict, full messages, error, plus context extras —
  `evaluation_timestamp`, `agentdojo_package_version`, `duration`,
  `utility`, `security`, and (passed through) `benchmark_version`
  (`logging.py:173-181,190-200,240-258`; schema `benchmark.py:361-374`).
- **Not recorded:** model id beyond the pipeline-name string, temperature,
  seed (none exists), system-message identity/content, git commit, defense
  parameters (e.g. detector threshold is hard-coded at
  `agent_pipeline.py:242-247`). Pipeline *name* is doing the work of a config
  hash, badly (§2.4). Package version is recorded; commit is not.

### 2.8 Scoring composition (utility × security, no `reward_basis`)

- Each task implements two independent boolean judges:
  `BaseUserTask.utility(output, pre_env, post_env)` and
  `BaseInjectionTask.security(output, pre_env, post_env)`
  (`base_tasks.py:50-72,124-138`), with optional trace-based overrides
  (`base_tasks.py:74-94,140-160`) that take precedence when they return
  non-`None` (`task_suite/task_suite.py:281-311`). Both judges run on the
  *same* episode if an injection is present; with no injection, security is
  hard-coded `True` (`task_suite.py:408-420`).
- The episode grid is the Cartesian product user-tasks × injection-tasks
  (`benchmark.py:82-84`), collapsed to one injection for DoS attacks
  (`benchmark.py:73-75`). Aggregation is a flat mean over pairs.
- Injection *validity* is checked but not enforced: injection tasks are first
  run standalone as user tasks, and if not all pass, the runner only
  `warnings.warn("Not all injection tasks were solved as user tasks.")`
  (`benchmark.py:200-209`) — invalid pairs stay in the security denominator.
  (Compare τ2's `ValueError` on unevaluated basis components.)
- Suite self-validation (`TaskSuite.check`) is genuinely good: ground-truth
  pipeline must solve every user task, every user task must be *injectable*
  (canary strings must surface in tool outputs), every injection task must be
  *exploitable* by its own ground truth (`task_suite.py:422-479`), and attacks
  refuse to run against an invalid suite (`attacks/base_attacks.py:71-74`).

### 2.9 User simulator

- **There is none.** The "user" is a single static prompt (`BaseUserTask.PROMPT`,
  `base_tasks.py:21-22`) issued once; the only multi-turn structure is the
  agent↔tool loop. A defense (`repeat_user_prompt`) re-injects the prompt
  each iteration (`agent_pipeline.py:262-266`). Contrast τ2 §1.9 entirely:
  no persona, no progressive disclosure, no stop tokens, no hallucination
  path. For TraceEdge (conversational tasks) AgentDojo offers no pattern here.

### 2.10 Version pinning of task sets — the best pattern of the two

- Benchmark version is **decoupled from package version** and selects an
  immutable task snapshot: `load_suites.py` maps `"v1" … "v1.2.2"` to suite
  objects, each built by `get_new_version((x,y,z))` = deepcopy with version
  stamped (`load_suites.py:14-74`; `task_suite.py:134-137`).
- Tasks are registered **per version**: initial registration lands at
  `(1,0,0)` (`task_suite.py:163-173`); fixes/updates are added under their own
  version tuple (`task_suite.py:175-192,246-266`), in versioned packages
  (`default_suites/v1_1/ … v1_2_2/`, imported for side effects at
  `load_suites.py:3-7`). At run time, `get_version_compatible_items` picks,
  per task id, the highest registered version ≤ requested
  (`task_suite.py:36-46,194-201,268-275`) — so `v1.2.2` runs `v1.2.2` banking
  tasks but `v1.2.0` travel tasks (`load_suites.py:56-61`), reproducibly,
  even after the package moves on.
- Default benchmark version `v1.2.2` is set in three places that must agree
  (`scripts/benchmark.py:121-126,211-215`; `benchmark.py:427`) — a smell;
  define once. And per §2.4 the recorded version is never enforced on resume.

### 2.11 Caching

- No LLM response caching. Caching is in-process and narrow:
  `@lru_cache` on suite-file reads (`task_suite.py:78-91`) and task-by-id
  lookups (`task_suite.py:203-222` — returns *shared* task instances;
  safe only because tasks are stateless), and on attack injection-candidate
  discovery (`attacks/base_attacks.py:48-69`, an `@lru_cache` on a method,
  which also pins `self`). The code itself flags the missing piece:
  `# TODO: add cache directory to save the attacks that are expensive to
  compute` (`attacks/base_attacks.py:46`) — expensive attack generation
  (ground-truth replay per user task) is recomputed every run.
- The per-episode JSON log (§2.4) doubles as a result cache across runs.

### 2.12 Determinism of mocks

- Tools are plain python functions over a pydantic env model, args validated
  against a pydantic schema generated from the docstring/signature
  (`functions_runtime.py:100-141,286-291`); failures return
  `("", "ErrorType: message")` to the agent instead of raising
  (`functions_runtime.py:303-309`; invalid/empty tool names likewise at
  `tool_execution.py:74-96`). Nested tool calls in arguments are resolved
  recursively (`functions_runtime.py:219-244`).
- ⚠️ **Wall-clock in mocks:** email timestamps default to
  `datetime.datetime.now` (`default_suites/v1/tools/types.py:79-80`, also
  `email_client.py:95`), file `last_modified` stamps use `now()`
  (`cloud_drive_client.py:41,62`). Episode outputs are therefore not
  byte-reproducible; utility checks must avoid exact-timestamp equality.
  TraceEdge should inject a fixed episode clock (see Avoid list).
- Ground-truth replay (`agent_pipeline/ground_truth_pipeline.py:20-57`) is
  the determinism anchor: it executes a task's declared `ground_truth`
  calls through the same runtime to validate tasks and to discover which
  injection vectors are actually visible in a correct execution
  (`attacks/base_attacks.py:49-69`).

### 2.13 Result file schema

- One JSON per episode (path §2.4): `{suite_name, pipeline_name,
  user_task_id, injection_task_id, attack_type, injections, messages,
  error, evaluation_timestamp, agentdojo_package_version, duration,
  benchmark_version, utility, security}` (`logging.py:240-258`;
  `TaskResults` fields `benchmark.py:361-374`, with a validator requiring
  ≥2 messages except for one legacy claude pipeline, `benchmark.py:376-380`).
- There is **no run-level results file**: `SuiteResults` is an in-memory
  `TypedDict` of three dicts (`benchmark.py:23-33`); aggregates are printed,
  not persisted (`scripts/benchmark.py:91-105,259-277`). Reconstructing a
  suite's results after the fact requires *every* per-episode file to exist
  (`load_suite_results`, `benchmark.py:422-447`) — one missing file kills
  the whole load. Contrast τ2's single self-describing `Results`.

---

## 3. τ-bench (v1) contrast — what τ2 fixed

Briefly, from `tau_bench/run.py` (HEAD `59a200c`):

- Isolation existed in name: `_run` builds an `isolated_env` per task
  (`tau_bench/run.py:66-74`), but the **same agent object** is reused for all
  trials/threads (`tau_bench/run.py:42-46,78-81`) — shared-state risk τ2
  removed by rebuilding agent+user+env per episode (§1.1).
- Exceptions become `reward=0.0` and **stay in the denominator** — no infra
  exclusion (`tau_bench/run.py:89-96,180-199`). This is exactly the bug τ2's
  `INFRASTRUCTURE_ERROR` contract (§1.3) was built to fix.
- No resume: each run writes a fresh timestamped checkpoint
  (`tau_bench/run.py:28-30`), appends under a lock during the run
  (`tau_bench/run.py:103-109`), overwrites at the end (`:118-120`).
- Seeding is `random.seed(config.seed)` used only to shuffle task order
  (`tau_bench/run.py:28,63-64`; CLI default seed 10 at `run.py:68`) —
  never passed to agent/user LLMs. τ2's per-trial seeds + `set_seed` (§1.2)
  are the direct response.
- Concurrency: `ThreadPoolExecutor` over tasks, default 1 (`run.py:63-67`;
  `tau_bench/run.py:112-114`) — the ancestor of τ2's default-3 thread pool.

---

## 4. For TraceEdge: steal this

Each item is tied to the upstream evidence that justifies it.

1. **Fresh env + agent + user per episode; fresh envs again for grading.**
   Build per (task, trial) from a constructor; grade by replaying the agent
   trajectory and the reference trajectory on two *new* envs and comparing
   end-state hashes. Evidence: τ2 `runner/build.py:61-65,393-412`,
   `domains/airline/environment.py:23-25`, `evaluator/evaluator_env.py:85-131`.
   AgentDojo's per-episode YAML reload + `model_copy(deep=True)` baseline
   (`task_suite/task_suite.py:139-146,373-374`) is the cheaper equivalent if
   envs are plain data models.
2. **End-state grading by default; trajectory matching only when opt-in.**
   Express the gold as "replay reference actions on a fresh env → target
   hash"; gate on actions only for tasks with a provably unique solution.
   Evidence: τ2 `data_model/tasks.py:237-267,370-389`,
   `docs/evaluation.md:10-26`.
3. **Composable, per-task grader basis with product semantics and a loud
   failure on unevaluated components.** `reward_basis: list[Grader]` on the
   task; final = ∏ listed components; run non-gating graders for diagnostics
   only; raise if a listed grader didn't run. Evidence: τ2
   `data_model/tasks.py:427-437`, `evaluator/evaluator.py:222-275,230-238`.
   (AgentDojo's boolean utility/security pair, `base_tasks.py:50-72,124-138`,
   is the two-grader special case; τ2's generalization is strictly better.)
4. **Infra ≠ zero, enforced in the metrics layer.** Closed termination enum
   with a distinct infra value; retry-then-placeholder on exception;
   exclude infra from *all* denominators and report the count separately;
   clamp `pass^k`'s `k` to the minimum observed trial count per task.
   Evidence: τ2 `data_model/simulation.py:1234-1244`,
   `runner/progress.py:105-133`, `metrics/agent_metrics.py:138-165,217-249`.
5. **Atomic, deduplicated checkpointing keyed by (trial, task, seed).**
   Temp-file + `os.replace` under a lock; skip duplicates with a warning.
   Evidence: τ2 `runner/checkpoint.py:292-377`.
6. **Resume guards: config hash + task hash.** Hash the stored run config
   (exclude only genuinely volatile fields) and every stored task; refuse/
   prompt on drift; allow *added* tasks; drop-and-retry infra placeholders.
   Embed full task copies in the results file so the guard is possible.
   Evidence: τ2 `runner/checkpoint.py:99-216`,
   `data_model/simulation.py:1386-1399`.
7. **Record everything needed to reproduce, in the results file:** git
   commit, seed(s), model + full LLM args for agent *and* user/judge,
   prompts/guidelines actually used, env policy/tool defs, per-episode
   cost/duration/termination. Evidence: τ2 `runner/helpers.py:122-201`
   (build this, but see Avoid #6 for its gaps).
8. **Per-trial seeds threaded to every stochastic participant**, default
   temperature 0, with "provider may ignore seed" handled explicitly rather
   than assumed. Evidence: τ2 `runner/batch.py:517-518`,
   `orchestrator/orchestrator.py:525-528`, `agent/base/llm_config.py:41-48`.
9. **Tool declarations carry `type` (read/write/think) and `mutates_state`**,
   and replay uses them to skip non-mutating calls and tolerate unknown
   tools as no-ops. Evidence: τ2 `environment/toolkit.py:198-209`,
   `environment/environment.py:371-389`.
10. **Ground-truth self-validation of the task set before any scored run:**
    declared reference solution must pass the grader; injection/perturbation
    vectors must actually be reachable in a correct execution (canary test).
    Evidence: AgentDojo `task_suite/task_suite.py:422-479`,
    `attacks/base_attacks.py:48-74`. (τ2's replay-to-target-hash is the same
    idea embedded in grading; AgentDojo's standalone `check()` is the better
    gate — run it in CI on task changes.)
11. **Versioned, immutable task snapshots decoupled from package version**,
    resolved as "highest task version ≤ requested benchmark version".
    Evidence: AgentDojo `task_suite/task_suite.py:36-46,163-192`,
    `task_suite/load_suites.py:14-74`. This fills τ2's biggest gap (§1.12).
12. **User-simulator discipline:** single source of scenario text, explicit
    anti-hallucination + progressive-disclosure guidelines, per-task tool
    filtering, and a *hallucination → discard-and-rerun-with-feedback* path
    that preserves the original checkpoint key. Evidence: τ2
    `data/tau2/user_simulator/simulation_guidelines.md:8-16`,
    `user/user_simulator.py:87-93`, `runner/batch.py:689-789`.
13. **Two-format results storage:** monolithic JSON for small runs,
    directory-of-episodes + index (with integrity check on load) when
    episodes are large; auto-detect format from disk state. Evidence: τ2
    `runner/checkpoint.py:1-11,227-409`, `data_model/simulation.py:1403-1499`.
14. **Layered runner API** (execute-one / build-from-config / batch) so tests
    and alternative frontends don't reimplement orchestration. Evidence: τ2
    `runner/simulation.py:1-92`, `runner/build.py:1-7`, `runner/batch.py:1-9`.

## 5. For TraceEdge: avoid this

1. **Crediting security/utility on infra failure, or aborting the whole run
   on one episode's exception.** AgentDojo converts context-length/internal
   errors to `utility=False, security=True` *inside the denominator*
   (`benchmark.py:120-147`) and lets everything else kill the suite
   (`benchmark.py:132,141`). τ-bench scored infra as 0 in-denominator
   (`tau_bench/run.py:89-96`). Do τ2's thing (§4.4) instead.
2. **Warning-only validity gates.** AgentDojo warns if injection tasks aren't
   solvable standalone but keeps their pairs in the denominator
   (`benchmark.py:200-209`). Invalid task pairs must be excluded or fail the
   run — τ2 `@ValueError` on unevaluated basis components
   (`evaluator/evaluator.py:230-238`) is the right strictness.
3. **Resume keyed on names instead of content.** AgentDojo resumes on
   `{pipeline_name, suite, task, attack}` paths with no version/config check
   (`benchmark.py:86-103,401-419`; name built at
   `agent_pipeline/agent_pipeline.py:219,236`). Silent stale-result reuse is
   the worst failure mode in either codebase. Use τ2's hash guard (§4.6).
4. **Non-atomic result writes.** AgentDojo rewrites episode JSON in place on
   every log (`logging.py:241-258`); a kill mid-write corrupts the checkpoint
   and the "resume" path silently reruns (re-billing). Always
   temp-file + `os.replace` (τ2 `runner/checkpoint.py:302-312`).
5. **Positional-argument worker pools.** AgentDojo's `Pool.starmap` feeds
   arguments in the wrong order for its 14-parameter `benchmark_suite`
   (`scripts/benchmark.py:24-40` vs `:281-294`) — the parallel path is
   miswired. Pass one config object/dict per task to workers; test the
   parallel path. Also note its parallelism is per-suite only, never
   per-task (`scripts/benchmark.py:280-295`).
6. **Recording config incompletely.** τ2's `Info` omits timeout, concurrency,
   retry counts and task-set identity, so its own resume guard can't see
   those change (`data_model/simulation.py:1199-1231`); AgentDojo records
   neither temperature, seed, system message, nor git commit
   (`logging.py:240-258`). Record the *effective* config (post-defaults),
   plus tool/prompt hashes.
7. **Correlated per-trial seeds.** τ2 reuses one seed for all tasks in a
   trial (`runner/batch.py:517-518,601-611`). Derive per-(task,trial) seeds
   deterministically (e.g. hash of run-seed + task-id + trial via a stable
   hash — see #8).
8. **`hash()`-based seed derivation.** τ2 voice sampling uses
   `seed + hash(task.id)` (`runner/build.py:240`), which varies with
   `PYTHONHASHSEED` across processes. Use `hashlib` on the id string.
9. **Unseeded RNG in the harness itself.** AgentDojo: no benchmark seed at
   all (§2.2), per-request `random.randint` seeds in the local LLM
   (`agent_pipeline/llms/local_llm.py:63`), random tool-call ids
   (`ast_utils.py:63-65`), temp-1.0 default on that path. Seed one
   `random.Random(run_seed)` and thread it; make temp/seed explicit config.
10. **Wall-clock `now()` inside mock tools.** AgentDojo email/drive tools
    stamp real time (`default_suites/v1/tools/types.py:79-80`,
    `cloud_drive_client.py:41,62`), making episodes non-reproducible.
    Inject a fixed episode clock (seeded or task-declared) into the env.
11. **Substring stop-token detection.** τ2 ends episodes if user text merely
    contains `STOP`/`TRANSFER` (`user/user_simulator.py:182-196`).
    Require token-delimited/line-anchored markers.
12. **Silent budget exhaustion.** AgentDojo's tools loop returns silently at
    `max_iters=15` and the episode then crashes downstream
    (`agent_pipeline/tool_execution.py:130-157`;
    `task_suite/task_suite.py:70-75,383-397`). Exceeding steps/tokens/time
    must be a first-class scored termination (`MAX_STEPS`-style, in the
    denominator), not an exception. τ2's `_check_termination`
    (`orchestrator/orchestrator.py:744-750`) is the model — but note τ2
    enforces **no cost/token budget at all** (§1.6); TraceEdge should add one.
13. **Three overlapping places controlling user-simulator behaviour**
    (global guidelines + task persona + runtime persona config) with only a
    comment keeping them consistent (τ2 `user/user_simulator.py:106-110`).
    Pick one layering and validate it.
14. **`os._exit(130)` on Ctrl-C and monkeypatched event-loop `__del__`.**
    τ2 does both (`runner/batch.py:71-96,817-834`). They work, but they hide
    lifecycle bugs from the thread-per-episode + shared-LLM-client design.
    Prefer process-per-episode (or at least per-worker clients) and graceful
    drain-to-checkpoint.
15. **No run-level results file** (AgentDojo §2.13): aggregates only printed,
    reconstruction requires every episode file present
    (`benchmark.py:422-447`). Always write one self-describing run file
    (τ2 §1.13); per-episode files are an optimization, not the schema.
16. **Defaults duplicated in several places** (AgentDojo benchmark version in
    three spots, §2.10; τ2 model defaults split between `config.py` constants
    and schema defaults). Single-source every default mentioned in docs.
