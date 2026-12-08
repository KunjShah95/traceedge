# TraceEdge — Product Requirements Document (PRD)

**Status:** Draft for review · **Version:** 0.2-PRD (Assurance Loop pivot) · **Date:** 2026-12-08
**Owner:** Final-year project · **Related:** [HLD](HLD.md) · [LLD](LLD.md) · [DB design](DB_DESIGN.md) · [Tech stack](TECH_STACK.md) · [ADR log](ADR.md) · [External sources](SOURCES.md) · [README](../README.md)

This is the single source of truth for what TraceEdge is, why it exists, what is in scope, and how scope changes.

---

## 1. Vision and thesis

> **Every agent incident becomes a signed regression test and an auditable assurance certificate.**

TraceEdge is not another LLM observability tool. Observability answers *what happened*. TraceEdge answers four harder questions:

1. Was the agent's claim **true**? (environment-derived oracle, not LLM judge)
2. Why did it fail? (attribution with cited evidence)
3. Can we **reproduce** it deterministically? (cassette + counterfactual replay)
4. Can we turn it into a **release gate and certificate** automatically? (Incident-to-Regression Compiler)

**Product name:** TraceEdge Assurance Loop.
**Research thesis:** unsupported success claims in autonomous agents can be detected, attributed, reproduced, and automatically compiled into regression tests with measurable precision, reproducibility and audit value.

---

## 2. Problem and differentiation

### The real problem
US market me Langfuse, LangSmith, Arize Phoenix, Braintrust, Patronus jaise players tracing, evals aur guardrails already dete hain. Ek aur "observability dashboard" startup nahi hai.

Unke paas jo **nahi** hai:
- Truth from environment state (sab self-reported ya LLM-judge par depend karte hain).
- Automatic conversion of a production failure into a regression test.
- Signed, tamper-evident evidence packet usable for audit/dispute.
- Counterfactual replay that answers "would this have succeeded without the fault?"
- A release gate/certificate tied to evidence, not to a score.

### Why this is unique
| Capability | Observability/eval vendors | TraceEdge |
|---|---|---|
| Trace and span capture | Yes | Via OTel (no reinvention) |
| Claim vs environment truth | Mostly self-reported / judge | Read-only verifier, independent identity |
| Incident → regression test | Manual eval authoring | **Compiler, automatic** |
| Evidence chain of custody | Not a design goal | Signed hash chain |
| Counterfactual replay | Limited | Core mechanism |
| Release assurance certificate | No | **Signed, reproducible** |

### Research questions
| ID | Question |
|---|---|
| RQ1 | Can unsupported success claims be detected reliably using environment-derived ground truth? |
| RQ2 | Which claim representation gives the best TPR/FPR trade-off? |
| RQ3 | Can root cause be attributed from trace evidence with acceptable accuracy? |
| RQ4 | Does counterfactual replay change conclusions about fault impact and recovery? |
| RQ5 | What is the overhead of verification at realistic event volumes? |
| RQ6 | Can a production incident be automatically compiled into a valid regression test? |

### Contributions
| ID | Contribution |
|---|---|
| C1 | Versioned, side-effect-free Outcome Contract DSL. |
| C2 | Evidence-grounded evaluator separating claim parsing from truth. |
| C3 | Failure attribution taxonomy with cited evidence. |
| C4 | Cassette + counterfactual replay. |
| C5 | **Incident-to-Regression Compiler** (novel mechanism). |
| C6 | **Signed Assurance Certificate + release gate**. |

---

## 3. Goals and non-goals

### In scope
- Framework-agnostic SDK with OTel-native traces and deny-by-default redaction.
- Deterministic demo agent + LangGraph + OpenAI Agents SDK adapters.
- Outcome contracts, read-only verifier, evaluator, verdict with confidence.
- **Incident-to-Regression Compiler**: failure → scenario + contract + cassette + pytest case.
- **Assurance Gate**: CI check that fails release when a claim is unsupported or a regression reappears.
- **Assurance Certificate**: signed report with evidence hashes and version pins.
- Attribution, fault injection, cassette and counterfactual replay.
- Benchmark runner, metrics, reproducibility manifest.
- Minimal read-only investigation dashboard.

### Explicitly out of scope
- Model training, fine-tuning, prompt optimisation.
- General APM/infrastructure monitoring.
- Kubernetes, Redis, PostgreSQL in local prototype (P4+ only).
- Supporting every agent framework at once.
- Any regulated-domain claim or advice. Scope stays with operational software agents.

---

## 4. Users and use cases

| Persona | Need | Flow |
|---|---|---|
| Agent developer | Why did the agent falsely claim success? | Trace → evidence → attribution → replay |
| QA / eval engineer | Turn failures into permanent tests | Incident → compiler → regression suite |
| Engineering manager | Evidence-based release decision | Assurance Gate → certificate |
| Researcher | Reproducible failure comparison | Scenario corpus → ablations → manifest |

**Primary use case:** agent claims `create_task` success after a timeout; TraceEdge detects `unsupported_success_claim`, attributes `tool_fault`, replays it, compiles a regression case, and issues a certificate showing that agent version fails that case.

---

## 5. Capability map

| Capability | Module | Phase |
|---|---|---|
| Trace emission, spans, context | `sdk/traceedge` | P0 done |
| Redaction + normalization | `redaction.py`, `collector.py` | P0 done |
| Storage and evidence | `storage.py` | P0 done → P4 |
| Outcome contracts + verifier | `contracts.py`, `verifier.py` | P1 |
| Evaluator | `evaluator.py` | P0 done → P1 |
| **Incident-to-Regression Compiler** | `compiler.py` | P1 |
| **Assurance Gate + Certificate** | `assurance.py` | P2 |
| Attribution / fault injection | `attribution.py`, `fault_injection.py` | P2 |
| Replay | `replay.py` | P0 done → P2 |
| Adapters | custom / LangGraph / OpenAI Agents | P0 → P3 |
| Benchmark + manifest | `benchmark/` | P1 → P5 |
| External benchmark adapter | `benchmark/external_adapter.py` | P5 |
| Local-model claim parser | `adapters/local_model.py` | P5 |
| Dashboard | `dashboard/` | P6 |

---

## 6. Functional requirements

| ID | Requirement | Priority | Acceptance |
|---|---|---|---|
| FR-01 | SDK emits OTel-compatible structured events | P0 | Done — 43 tests pass |
| FR-02 | Nested async spans inherit parent | P0 | Done |
| FR-03 | Deny-by-default redaction | P0 | Done; no secrets persisted |
| FR-04 | Durable, replayable storage | P0 → P4 | SQLite local done; queue + WORM in P4 |
| FR-05 | Versioned side-effect-free contracts | P1 | Zero writes from probe; version pinned |
| FR-06 | Read-only verifier with separate identity | P1 | Negative write test passes |
| FR-07 | Structured claim → entailment → keyword ladder | P0 → P1 | Done at baseline |
| FR-08 | Evaluator emits verdict + confidence | P0 done | False success detected |
| FR-09 | Evidence bundle with hashes + chain | P0 → P1 | Verdict references hashes |
| FR-10 | Attribution with cited spans | P2 | Each class cites span IDs |
| FR-11 | Typed fault injection | P2 | 7 fault classes seeded |
| FR-12 | Cassette record/replay | P0 done | Deterministic |
| FR-13 | Counterfactual replay | P2 | One variable changed |
| FR-14 | Benchmark runner + metrics | P1 → P5 | TPR/FPR/CIs |
| **FR-21** | **Compile incident → regression case** | P1 | Given a false-success verdict, emit scenario + contract + cassette + pytest case |
| **FR-22** | **Regression suite re-runs across agent versions** | P2 | Old incident fails new agent if unfixed |
| **FR-23** | **Signed Assurance Certificate** | P2 | Versions, metrics, evidence hashes, HMAC signature |
| **FR-24** | **Assurance Gate CLI/action** | P2 | Non-zero exit on unsupported claim or regression |
| FR-20 | Core imports no provider SDK | P0 | CI guard passes |
| FR-28 | Ingest external benchmark records into normalized cases | P5 | τ-bench/BFCL/AgentDojo/xLAM formats load via JSONL |
| FR-29 | Local-model claim parser (Ollama) | P5 | Structured JSON parse; fallback to baseline on error |
| FR-30 | Compare TraceEdge verdicts with benchmark ground truth | P5 | Agreement/TPR/FPR manifest generated |

---

## 7. Non-functional requirements

| ID | Requirement | Target |
|---|---|---|
| NFR-01 | Ingest-to-verdict latency | p95 < 5s at 10k events/s/tenant |
| NFR-02 | Ingest completeness | ≥99.9% + dropped counter |
| NFR-03 | Availability | 99.5% control plane; 30-min queue buffer |
| NFR-04 | Reprocessing | 7 days re-evaluated in 4h |
| NFR-05 | Security | Double redaction, mTLS, least privilege, envelope encryption |
| NFR-06 | Portability | Local/offline mode; core framework-agnostic |
| NFR-07 | Interoperability | OTel GenAI semconv + `traceedge.*` |
| NFR-08 | Determinism | Cassette replay fidelity measured |
| NFR-09 | Test quality | ≥80% core coverage |
| NFR-10 | Change discipline | ADR + PRD update per architecture change |
| NFR-11 | Audit readiness | Hash chain, signed certificates, retention + legal hold |

---

## 8. Current state (2026-12-08)

| Item | Status |
|---|---|
| PRD / HLD / LLD / DB / Tech stack / diagrams | Draft, linked |
| M1 SDK + core code | Done — events, context, redaction, storage, collector, tracer, evaluator, replay |
| Tests | 69 passing (full Docker stack up) |
| Stability gate | `scripts/verify_m2.py` — 8/8 checks pass on repeat runs |
| Scale hardening | ✅ Live stack; ClickHouse roundtrip, Postgres RLS isolation, S3 evidence roundtrip verified |
| Experiments (M5) | ✅ 50 scenarios; TPR 1.0 [0.9011-1.0]; FPR 0.0 [0-0.2039]; per-fault + ablation manifest |
| Dashboard (M6) | ✅ Read-only HTML report and stdlib HTTP server |
| M3 attribution + injection + counterfactual | Done — `tool_fault` with cited spans, 7 typed faults, verdict flip |
| CLI + real custom agent | Done — `traceedge` CLI + `CustomTaskAgent` |
| Example | `examples/false_success.py` detects `unsupported_success_claim` |
| Assurance Loop modules (compiler, certificate) | Done |
| Contracts + verifier + LangGraph adapter | Done |
| Benchmark | Done — 20 scenarios, TPR 1.0, FPR 0.0 |
| External benchmark comparison | Done — 12 synthetic cases, 100% label agreement |
| Local model | Done — `qwen2.5:0.5b` parser, 12/12 agreement |
| Dashboard | Not started |

---

## 9. Milestone plan

| Milestone | Window | Scope | Exit |
|---|---|---|---|
| M0 Design baseline | Dec 2026 | PRD/HLD/LLD/ADRs/diagrams | Pivot accepted |
| M1 Vertical slice | Dec 2026 | FR-01/02/03/04/07/08/09/12 | **Done** |
| M2 Assurance Loop core | Jan 2027 | FR-05/06/21/22/23/24, 20 scenarios | **Done** — incident → regression → certificate works end to end |
| M3 Attribution + injection | Feb 2027 | FR-10/11/13 | **Done** — taxonomy v1 with cited spans; 7 typed faults; counterfactual verdict flip |
| M4 Scale hardening | Mar 2027 | NFR-01..11 + infra | **Done** — 5 services live; 10 integration tests pass |
| M5 Experiments + paper | Apr 2027 | 50+ scenarios, ablations, CIs | RQ1–RQ6 answered with manifest |
| M6 Dashboard + release | May 2027 | read-only viewer, SDK 0.2 | Design-partner feedback |
| M7 Fine-tuning (future, not committed) | Post-stabilization | Collect normalized corpus → SFT/LoRA small model → re-benchmark | Platform stable + adapters shipped + dataset license review |

---

## 10. Change management

1. Add CR entry → 2. impact analysis → 3. accept/defer/reject → 4. update PRD → HLD → ADR → diagram → 5. implement with tests.

| CR-ID | Date | Change | Decision |
|---|---|---|---|
| CR-001 | 2026-12-08 | Reframe from tracing tool to evidence/verification system | Accepted |
| CR-002 | 2026-12-08 | Adopt OTel substrate | Accepted |
| CR-003 | 2026-12-08 | Dashboard moved to final phase | Accepted |
| CR-004 | 2026-12-08 | DSL=YAML, parser=local, evaluation spans always retained | Pending sign-off |
| **CR-005** | **2026-12-08** | **Pivot to Assurance Loop: Incident-to-Regression Compiler + Assurance Certificate + release gate. This is the differentiator vs US tracing/eval vendors. No vertical-specific scope.** | **Proposed** |

---

## 11. Dependencies and assumptions
Python 3.11+, Pydantic 2, OTel SDK, SQLite (early), FastAPI (late), local parser model, no production secrets in development.

## 12. Risks
| Risk | Mitigation |
|---|---|
| Competitors copy compiler | Publish benchmark; keep evidence/audit primitive strong |
| Regression cases become stale | Contract version pinning + reprocessing |
| Data leakage in traces | Redaction at SDK and collector; negative tests |
| Scope creep | Phase exits; dashboard last |
| Synthetic-only faults | At least one real framework adapter by M3 |

## 13. Success metrics
TPR, FPR, attribution accuracy, evidence completeness, replay fidelity, **regression conversion rate**, **certificate reproducibility**, **release-gate escape rate**, verification overhead — all with CIs.

## 14. Traceability
RQ1→FR-05/06/08; RQ2→FR-07; RQ3→FR-10; RQ4→FR-11/13; RQ5→FR-03/04; **RQ6→FR-21/22**.

## 15. Open questions
| ID | Question | Default |
|---|---|---|
| Q1 | Contract DSL | Declarative YAML sandbox |
| Q2 | Claim parser | Local model |
| Q3 | Sampling | Evaluation spans always retained |
| Q4 | Certificate format | JSON + HMAC, portable across CI |
| Q5 | Benchmark licensing | Open synthetic corpus; attribute external sources |
| Q6 | Fine-tuning base model | Qwen2.5-1.5B or LFM3-1.7B via LoRA/QLoRA, only after M6 |
| Q7 | Local parser default | `qwen2.5:0.5b` via Ollama; keyword fallback |

## 16. External benchmarks and future fine-tuning

### Public sources considered (GitHub repos primary, arXiv papers for method, license-aware)
Full curated list: [docs/SOURCES.md](SOURCES.md).

| GitHub source | License | Why relevant |
|---|---|---|
| [sierra-research/tau-bench](https://github.com/sierra-research/tau-bench) | MIT | Final **database state** vs goal state — same oracle idea as TraceEdge |
| [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench) | MIT | Dual-control agent-user interaction; note 2.0 scores not comparable with 1.x |
| [ShishirPatil/gorilla (BFCL)](https://github.com/ShishirPatil/gorilla) | Apache-2.0 | AST-level tool-call grading, multi-turn backend state |
| [ethz-spylab/agentdojo](https://github.com/ethz-spylab/agentdojo) | MIT | Recorded agent runs, correct vs injected steps |
| [THUDM/AgentBench](https://github.com/THUDM/AgentBench) | Apache-2.0 | 8 environments, documented failure reasons (IF/IA/TLE/etc.) |

Key arXiv papers: τ-bench 2406.12045, AgentBench 2308.03688, TRAIL 2505.08638, AgentErrorTaxonomy 2509.25370, ToolMind 2511.15718. Hugging Face Hub is treated as a distribution mirror, not the primary source.

### Current experiment (v0.2)
`benchmark/external/sample.jsonl` contains **12 synthetic, format-compatible** cases (not copied from any dataset). Each carries `case_id`, `source`, `license`, `task`, `claim`, `final_state`, `goal_state`, `benchmark_success`.
`benchmark/external_adapter.py` compiles `goal_state` into a TraceEdge contract; `benchmark/external_runner.py` compares TraceEdge verdicts to benchmark labels.

Results (`benchmark/results/external_comparison.json`, `external_local_model.json`):
- keyword/structured baseline: 12/12 agreement, TPR 1.0, FPR 0.0
- local `qwen2.5:0.5b` claim parser via Ollama: 12/12 agreement

These are **simulation results on synthetic data**, not official benchmark scores.

### Future fine-tuning plan (post-stabilization, not committed)
1. Collect licensed datasets + de-identified TraceEdge incident traces into a normalized corpus (`case_id`, context, claim, goal state, verdict, evidence hash).
2. Deduplicate by content hash; exclude non-commercial-licensed rows from commercial use (e.g., OpenDialKG-derived HaluEval rows).
3. Derive labels from **goal-state comparison**, never from LLM-as-judge.
4. Convert to SFT records: `(tools, request, transcript) → claim + outcome + classification`.
5. Fine-tune a small local model (Qwen2.5-1.5B or LFM3-1.7B) with LoRA/QLoRA on the RTX 4060 8GB setup; keep base model frozen and record adapter hashes.
6. Evaluate on held-out benchmark splits **and** TraceEdge regression suite; release only if no degradation in TPR/FPR or replay fidelity.
7. Publish a reproducibility manifest: dataset hashes, seed, adapter hash, evaluator version.

No fine-tuned model exists in v0.x. This is a roadmap item gated on platform stability and framework adapters.

## 17. Glossary
**Incident-to-Regression Compiler** — converts a verified failure into a replayable regression case. **Assurance Certificate** — signed report of a release's evidence and metrics. **Cassette** — deterministic recorded I/O + clock + RNG seed. **Derived view** — output recomputable from immutable raw events.
