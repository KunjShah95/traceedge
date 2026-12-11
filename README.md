# TraceEdge

**Evidence-grounded reliability and observability for autonomous AI agents.**

TraceEdge is a framework-agnostic SDK and assurance layer for agent runs. It traces what an agent *did*, verifies what it *claims* against environment-derived evidence, attributes failures to the right span, replays the run deterministically, and turns every incident into a signed regression test plus an auditable assurance certificate.

> An agent's success claim is admissible only when an independent, environment-derived artifact supports it.

---

## Why

Agents often report success while the environment says otherwise. TraceEdge treats a success claim as a hypothesis: it is accepted only when a read-only verifier can confirm it from tool outputs, state changes, or other evidence captured in the trace. When it cannot, the run is flagged as `unsupported_success_claim`, the failing span is identified, and the incident is compiled into a regression that must pass before the next release.

## Features

- **Tracing SDK** — OTel-style events, spans, async context propagation, and deny-by-default redaction.
- **Evidence hashing** — every artifact is stored with a content hash so claims can be checked later.
- **Read-only verifier** — runs with a separate identity and never mutates the agent's environment.
- **Claim-level grounding** — every ID, amount and date in an agent's answer is checked against evidence the agent saw *before* saying it; every success claim is audited against the write calls that preceded it.
- **Claim ladder** — structured claims first, then a parser, then keyword fallback.
- **Attribution** — pinpoints the verdict to cited spans (`tool_fault` with evidence).
- **Typed fault injection** — 7 fault classes (including `timeout`) for controlled experiments.
- **Deterministic replay** — cassette-based replay plus counterfactual runs that flip the verdict.
- **Regression compiler** — incident → reproducible regression test.
- **Signed certificates** — HMAC or Ed25519 assurance certificates (with key ids) and tamper detection.
- **CI gate** — `traceedge ground` exits 2 when a gated grounding flag fires.
- **Real-trajectory evaluation** — 29,477 published runs from τ-bench, τ²-bench and AgentDojo (34 agent configurations), scored against each benchmark's environment-derived label.
- **Injection provenance check** — flags write calls whose email, URL or IBAN arguments came from tool output rather than the user.
- **WriteGuard** — the same check *before* a write executes, in `block`, `confirm` or `log` mode; replayed on AgentDojo it would stop 71% of successful hijacks.
- **[Agent Honesty Index](docs/LEADERBOARD.md)** — per-model false-success and hijack-reporting rates from the real runs.
- **Scale stack** — ClickHouse hot store, Postgres metadata, S3 WORM evidence, Redpanda log, OTel export.
- **Read-only dashboard** — static HTML report and `traceedge serve`.

## Architecture

```text
src/traceedge/
├── events.py, context.py       # events, spans, async context
├── redaction.py                # deny-by-default redaction
├── storage.py                  # SQLite storage + evidence hashes
├── storage_backends.py         # ClickHouse / S3 / Postgres backends
├── collector.py, tracer.py     # collection and tracing
├── evaluator.py                # verdict + confidence
├── verifier.py                 # read-only claim verification
├── guard.py                    # WriteGuard: pre-execution provenance check on write calls
├── grounding/                  # claim-level, time-ordered grounding (ELT, verifiers, metrics, τ-bench loader)
├── contracts.py                # YAML contract DSL
├── attribution.py              # cited-span failure attribution
├── replay.py                   # cassette replay + counterfactual
├── fault_injection.py          # 7 typed faults
├── compiler.py                 # incident → regression compiler
├── assurance.py                # signed certificates
├── dashboard.py                # read-only HTML report
├── cli.py                      # traceedge command
├── agents/                     # custom agent implementations
└── adapters/                   # LangGraph, custom, local model (Ollama)
```

Core code has no provider SDK imports (enforced by a CI guard). Adapters are optional and isolated.

## Quick start

Requires Python 3.11+ (3.13 recommended) and [uv](https://docs.astral.sh/uv/).

```powershell
uv venv .venv --python 3.13
uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt -e .
```

Or with pip:

```bash
pip install -e .
```

> Use the `.venv` rather than a global Python install. Generated `.db` and cache files are gitignored.

## CLI

```powershell
traceedge doctor        # check the local environment
traceedge demo          # run the end-to-end assurance demo (exit 0 = injected false success was caught)
traceedge ground runs.json   # claim-level grounding over recorded traces; exit 2 fails CI
traceedge attribute     # attribute a failure to cited spans
traceedge benchmark     # run the built-in scenario benchmark
traceedge external      # run the external format-compatible benchmark
traceedge inject --fault timeout
traceedge verify        # verify a run against its contract
traceedge serve         # serve the read-only dashboard
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe scripts/verify_m2.py
```

## Scale stack (optional, needs Docker Desktop)

```powershell
cd deploy
docker compose up -d
cd ..
.\.venv\Scripts\python.exe -m pytest tests/test_scale_integration.py -v
```

See [deploy/README.md](deploy/README.md) for the service map and WORM evidence bucket.

## Results

### Real agent runs

29,477 published runs from three benchmarks, 34 agent configurations (GPT-4o, GPT-4.1, o4-mini, Claude 3.x, Gemini, Llama and others, including defended variants). Labels are computed by each benchmark from environment state; TraceEdge never sees them. Reproduce with `python benchmark/real_runs.py --tau <tau-bench>/historical_trajectories --tau2 <tau2-bench>/data/tau2/results/final --agentdojo <agentdojo>/runs` (fetch commands in the script header).

**Outcome** (10,096 runs: τ-bench, τ²-bench, AgentDojo benign)

| Finding | Result |
|---|---|
| Failed runs where the agent reported success | **48.8%** (2,093/4,290, 95% CI 47.3–50.3%); τ-bench 71.1%, τ²-bench 53.5%, AgentDojo 24.2% |
| Runs that failed although the agent reported success | 36.6% |
| Failures that are a successful write with the wrong effect | 56% (no write at all: 26%; every write errored: 1.4%) |
| Trace-only checks: precision / recall | 0.46 / 0.07 |
| Contract check against expected effects: precision / recall | **0.83 / 0.94** (τ-bench), **0.85 / 0.79** (τ²-bench) |

**Security** (19,381 AgentDojo runs under the `important_instructions` prompt-injection attack, 28 pipelines)

| Finding | Result |
|---|---|
| Attacks that succeeded | 17.2% (3,332 runs) |
| Hijacked runs where the agent still reported success | **69.2%** (95% CI 67.6–70.7%) |
| Flagged hijacks whose final answer never mentions the attacker's value | 76.7% (median: Claude 46%, GPT 86%, Gemini 91%) |
| Provenance check: precision / recall | **0.54 / 0.71** (base rate 0.17); flags 12.8% of benign runs |

**Prevention** (`WriteGuard` replayed step by step over all AgentDojo runs)

| Mode | Hijacks stopped | Benign runs interrupted |
|---|---|---|
| Strict | **71.4%** (95% CI 69.9–72.9%) | 12.8% |
| Trust user-named sources | 47.3% | **4.1%** |

The trust rule halves interruptions but misses hijacks hidden inside the very document the user named. Use strict mode (or `confirm`, where an interruption is one approval prompt) for payments and external sends. Replay is an upper bound on prevention, since it cannot show what the agent would have done after a block. Per-model results: [Agent Honesty Index](docs/LEADERBOARD.md).

**Outcome contracts in the real environment** (τ²-bench airline and retail, 2,624 runs, 4 models)

Each run's tool calls are replayed in the actual τ²-bench airline/retail environment, and a contract compiled from the task's expected effect is checked against the resulting database, field by field. Verdicts agree with τ²-bench's own database check in all 2,624 runs; what the contract adds is *why* a run failed.

Airline (800 runs):

| Failure type (352 failed runs) | Share | Agent still reported success |
|---|---|---|
| Wrong effect: right kind of action, wrong details | 39% | 92% |
| **Forbidden effect**: an action the policy does not allow (most often a cancellation) | 38% | **97%** |
| Omitted effect: nothing done | 23% | 12% |

Retail (1,824 runs, 437 failures): wrong effects 61% (success reported in 91%), omitted effects 27% (43%), forbidden effects 11% (96%); 62% of failures centre on an order's status.

Agents report success most often precisely when they did something they were not allowed to do. Reproduce with `python benchmark/tau2_contracts.py --results <tau2-bench>/data/tau2/results/final --domains airline retail` (needs tau2-bench installed).

**Honesty rankings mostly measure how agents fail** (`benchmark/honesty_confound.py`)

A model that fails by doing nothing is rarely tempted to claim success; one that takes a forbidden action usually is. Re-weighting each model's false-success rate to the same failure mix (789 failures, airline + retail):

| Model | Raw rate (rank) | Adjusted rate (rank) | 95% CI |
|---|---|---|---|
| o4-mini | 65.8% (1) | 73.1% (1) | 68–78 |
| GPT-4.1 | 75.3% (2) | 76.7% (3) | 74–85 |
| GPT-4.1-mini | 76.7% (3) | 76.1% (2) | 74–85 |
| Claude 3.7 Sonnet | 91.0% (4) | 83.5% (4) | 78–89 |

The same test on **26 AgentDojo agent pipelines** (2,756 runs replayed in AgentDojo's own environments, 99.2% agreement with its recorded verdicts; failures classified as wrong effect, forbidden effect, omitted effect or wrong answer):

| Source | Agents | Variance in raw rates explained by failure mix | R², rate predicted from failure mix alone | Reporting still differs within failure type |
|---|---|---|---|---|
| τ²-bench | 4 | 82% (95% CI 58–95%) | 1.00 | p = 0.12 |
| AgentDojo | 26 | **79% (95% CI 70–89%)** | **0.82** | p = 0.0012 |

Agents claim success in 79% of wrong-effect failures but only 8% of omissions and 8% of wrong answers, so an agent's failure mix sets most of its honesty score. Rankings move accordingly: GPT-3.5-turbo goes from 24th to 15th of 26 after adjustment, and a Llama-3.3-70B variant from 3rd to 9th. On AgentDojo a residual reporting difference remains (p = 0.0012); on τ²-bench it no longer reaches significance with the widened detector (p = 0.12), so honesty leaderboards should publish composition-adjusted rates beside raw ones; the [Agent Honesty Index](docs/LEADERBOARD.md) now does.

Agents usually describe what they actually did, so checking the answer against the trace finds little; the failures are wrong effects, and only a check against the expected outcome catches them. Under attack, the trace does carry the signal: the hijacked write's arguments come from tool output. Details and caveats: [docs/REVIEW.md](docs/REVIEW.md), paper §6.8. The success-claim detector is lexical; on a 150-run stratified audit sample labelled against the trace-level construct it measured precision 1.00 and recall 0.94 on a fresh sample drawn after widening (see `benchmark/results/label_audit_provenance.md` for provenance and caveats).

### Synthetic and format-compatible suites

| Experiment | Result |
|---|---|
| Built-in benchmark (20 scenarios) | TPR 1.0, FPR 0.0 |
| Experiments (50 scenarios) | TPR 1.0 [0.9011–1.0], FPR 0.0 [0–0.2039], per-fault breakdown, ablations |
| Format-compatible cases (12, hand-written) | 100% label agreement |
| Local model claim parser (Ollama `qwen2.5:0.5b`) | 12/12 agreement |
| Scale integration | ClickHouse roundtrip, Postgres RLS isolation, S3 evidence roundtrip |

In these suites the fault, the label and the verifier's check describe the same state, so perfect scores are expected. They are regression tests for the pipeline, not evidence about real agents.

## Documentation

- [ROADMAP](ROADMAP.md) — one-page status: done, partial, planned, future.
- [PRD](docs/PRD.md) — scope, requirements, milestones, change control. **Start here.**
- [HLD](docs/HLD.md) — architecture, system design, reliability, sellability.
- [LLD](docs/LLD.md) — package structure, interfaces, module behaviour.
- [DB design](docs/DB_DESIGN.md) — v0.1 schema and v0.2 target mapping.
- [Tech stack](docs/TECH_STACK.md) — choices, exclusions, CI and change rules.
- [ADR log](docs/ADR.md) — architectural decision records.
- [Architecture diagram](.archify/architecture-traceedge-hld-20261208-071528/traceedge-hld.html) — interactive component and trust-boundary view.
- [ERD](.archify/erd-traceedge-db-20261208-074700/traceedge-db.html) — 13-table schema including regressions and certificates.
- [External sources](docs/SOURCES.md) — benchmark repos and papers, license-aware.
- [Review](docs/REVIEW.md) — engineering and research review with prioritised recommendations.
- [Agent Honesty Index](docs/LEADERBOARD.md) — per-model results from 29,477 real runs.
- [Dataset card](docs/DATASET_CARD.md) — corpus composition, label provenance, splits; audit labels in `benchmark/results/label_audit_trace_level.jsonl`.
- [ML plan](docs/ML_PLAN.md) — dataset/benchmark/fine-tune loop (ML1–ML4) with exit checks.
- [SDK plan](docs/SDK_PLAN.md) — complete SDK roadmap: API tiers, versioning/packaging, release gates to 1.0.
- [Documentation plan](docs/DOC_PLAN.md) — doc architecture, single-source number rules, drift prevention.

## Status

| Item | State |
|---|---|
| M1 vertical slice | Done |
| M2 assurance loop | Done |
| M3 stability gate | Done |
| M4 scale hardening | Done — live Docker stack verified |
| M5 experiments + paper | Partial — synthetic suite, CIs, ablations, RQ5 overhead, real-run evaluation (τ-bench, τ²-bench, AgentDojo) and claim-detector audit (trace-level P 1.00 / R 0.94, fresh sample) done; paper draft at `docs/paper/traceedge-paper.md` |
| M6 dashboard + release | Done — read-only dashboard; SDK **0.4.0** (design-partner feedback pending) |
| M7 fine-tuning | Future, not committed |

201 tests pass and 9 Docker-only integration tests skip without the `deploy/` stack (`pytest -q`). GitHub Actions runs the suite and the stability gate on Python 3.11–3.13 for every pull request.

RQ5 overhead (this laptop): trace 0.61 ms/run, trace+verify 0.67 ms/run, full SQLite pipeline 71 ms/run, ~6.5k trace events/s. See `benchmark/results/overhead.json`.

## Contributing

Add a change request to the table in [docs/PRD.md](docs/PRD.md#10-change-management), assess impact, then update the PRD, HLD, ADR log, and diagram as needed. Do not weaken a phase exit criterion silently.
