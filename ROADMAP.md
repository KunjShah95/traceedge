# TraceEdge Roadmap

**Updated:** 2026-12-08 · **Sources of truth:** [PRD](docs/PRD.md) (requirements) · [HLD](docs/HLD.md) (architecture) · [ADR log](docs/ADR.md) (decisions)

Legend: ✅ done · 🟡 partial · ⬜ planned · 💤 future, not committed

---

## 1. Product direction (locked)

> **Every agent incident becomes a signed regression test and an auditable assurance certificate.**

Market context: US observability/eval vendors (Langfuse, LangSmith, Arize Phoenix, Braintrust, Patronus) cover tracing, evals and guardrails. TraceEdge's differentiation is the **Assurance Loop**: environment-derived truth → attribution → deterministic replay → automatic regression compilation → signed release certificate.

---

## 2. Design baseline (M0) ✅

| Item | Status |
|---|---|
| PRD, HLD, LLD | ✅ `docs/` |
| DB design v0.1 + v0.2 mapping | ✅ `docs/DB_DESIGN.md` |
| Tech stack finalized | ✅ `docs/TECH_STACK.md` |
| ADR-001 … ADR-010 | ✅ all Accepted |
| Architecture diagram | ✅ `.archify/architecture-traceedge-hld-20261208-071528/` |
| ERD (13 tables) | ✅ `.archify/erd-traceedge-db-20261208-074700/` |
| External sources curated (GitHub + arXiv) | ✅ `docs/SOURCES.md` |

---

## 3. Milestones

| Milestone | Planned window | Scope | Exit criterion | Status |
|---|---|---|---|---|
| **M1 Vertical slice** | Dec 2026 | OTel-style SDK, context propagation, SQLite storage, evaluator, cassette replay | False success detected, replay reproducible, tests green | ✅ |
| **M2 Assurance Loop core** | Jan 2027 | Contract DSL, read-only verifier, LangGraph adapter, attribution, 7 typed faults, counterfactual, regression compiler, signed certificate, CLI, 20-scenario benchmark, external comparison, local model parser | Incident → regression → certificate works end to end | ✅ Dec 2026 (ahead of plan) |
| **M3 Stability gate** | Dec 2026 | Repeatable audit (`scripts/verify_m2.py`) | 8/8 checks pass on repeat runs | ✅ |
| **M4 Scale hardening** | Mar 2027 | ClickHouse/S3 backends, OTel export, migration, `deploy/` stack, RLS SQL, integration tests | Live stack verified via Docker | ✅ Dec 2026; 5 services live; 10 Docker-only integration tests (skip without the stack) |
| **M5 Experiments + paper** | Apr 2027 | 50+ scenarios, ablations, confidence intervals, reproducibility manifest, RQ1–RQ6 | Statistically defensible results | 🟡 synthetic suite + CIs + ablations + RQ5 done; real-run evaluation (28,565 runs, 3 benchmarks) done; claim-detector human validation and state-based τ-bench contracts pending |
| **M6 Dashboard + release** | May 2027 | Read-only investigation UI, docs, SDK 0.2 | Design-partner feedback | ✅ Dec 2026; dashboard done; SDK 0.3.0 (design-partner feedback pending) |
| **M7 Fine-tuning** | post-stabilization | Licensed corpus → LoRA/QLoRA small model → held-out re-benchmark | No TPR/FPR/replay-fidelity degradation | 💤 not committed |

---

## 4. Feature roadmap by capability

| Capability | Requirement | Status |
|---|---|---|
| Trace emission, spans, async context | FR-01/02 | ✅ |
| Deny-by-default redaction | FR-03 | ✅ |
| SQLite storage + evidence hashes | FR-04/09 | ✅ |
| Read-only verifier + separate identity | FR-05/06 | ✅ |
| Claim ladder (structured → parser → keyword) | FR-07 | ✅ |
| Evaluator verdict + confidence | FR-08 | ✅ |
| Attribution with cited spans | FR-10 | ✅ |
| Typed fault injection (7 classes) | FR-11 | ✅ |
| Cassette replay + counterfactual | FR-12/13 | ✅ |
| 20-scenario benchmark + metrics | FR-14 | ✅ (TPR 1.0, FPR 0.0) |
| Core has no provider SDK imports | FR-20 | ✅ CI guard |
| Incident → regression compiler | FR-21 | ✅ |
| Regression suite across versions | FR-22 | ✅ |
| Signed assurance certificate | FR-23 | ✅ (HMAC, tamper test) |
| Assurance gate (CLI exit code) | FR-24 | ✅ `traceedge ground` exits 2 on gated flags (`demo` exits 0 when it catches the injected false success) |
| External benchmark adapter | FR-28 | ✅ 12 synthetic format-compatible cases |
| Local-model claim parser (Ollama) | FR-29 | ✅ `qwen2.5:0.5b` |
| Benchmark comparison manifest | FR-30 | ✅ 100% label agreement |
| OTel Collector ingest pipeline | NFR-07 | 🟡 config written, not running |
| ClickHouse hot store | NFR-01 | 🟡 backend + DDL ready, integration test skipped |
| S3 WORM evidence | NFR-11 | 🟡 local + S3 client paths ready, bucket config written |
| Postgres metadata + RLS | NFR-11 | 🟡 DDL ready, store code pending |
| Redpanda durable log | NFR-02 | 🟡 compose config ready |
| Multi-tenancy enforcement | FR-19 | 🟡 schema ready, RLS live test pending |
| Air-gap mode | NFR-13 | 🟡 local parser + no-egress design |
| Read-only dashboard | FR-16/17 | ✅ |
| Claim-level grounding (temporal rule, success audit, action mismatch) | new | ✅ `traceedge.grounding` |
| Real-run evaluation (τ-bench, τ²-bench, AgentDojo; 28,565 runs) | new | ✅ `benchmark/real_runs.py` |
| Injection provenance check | new | ✅ `write_args_from_tool_output` flag |
| Pre-execution write guard | new | ✅ `traceedge.guard.WriteGuard` (block / confirm / log) |
| Agent Honesty Index | new | ✅ `docs/LEADERBOARD.md` |
| CI on pull requests | NFR | ✅ `.github/workflows/ci.yml` |

---

## 5. Experiment plan (M5)

| Research question | Experiment | Metric |
|---|---|---|
| RQ1 detection | 50+ scenarios across 7 fault classes | TPR / FPR with 95% CI |
| RQ2 claim representation | keyword vs structured vs local-model parser | TPR / FPR / latency |
| RQ3 attribution | Each verdict vs ground-truth cause | Attribution accuracy |
| RQ4 counterfactual | Fault removed / recovery swapped | Verdict flip rate |
| RQ5 overhead | Events/s vs added latency | p95 overhead |
| RQ6 regression conversion | Compile incident → re-run on next version | Conversion rate / escape rate |

Reproducibility manifest: dataset hashes, seed, model version, contract hash, container digest.

---

## 6. Risks and mitigations

| Risk | Mitigation |
|---|---|
| US vendors copy the compiler | Publish benchmark + keep evidence/audit primitive strong |
| Contracts costly to author | Small portable YAML contracts + goal-state compiler |
| Synthetic-only faults | Real LangGraph/OpenAI Agents adapters by M5 |
| Docker/infra unavailable | Deployables checked in; integration tests skip safely |
| Scope creep | Phase exit criteria; dashboard last |

---

## 7. Immediate next actions

Prioritised from [docs/REVIEW.md](docs/REVIEW.md):

1. ⬜ Human-label `benchmark/results/real_runs_audit_sample.jsonl` (150 rows) and report claim-detector precision and recall with CIs.
2. ✅ State-based contracts on τ²-bench airline, replayed in the real environment (`benchmark/tau2_contracts.py`; 800/800 agreement, field-level failure attribution). Next: retail and telecom, and hand-written postconditions that accept alternative valid solutions.
3. ⬜ Rebuild the synthetic corpus around real failure modes (wrong arguments, missing write, extra write).
4. ⬜ Per-node LangGraph instrumentation and one live agent run end to end.
5. ⬜ Ed25519 certificates with key IDs; calibrate or rename fixed confidence values.
6. ⬜ Start Docker Desktop and run `deploy/docker-compose.yml`; verify the skipped integration tests.
7. ⬜ SWE-bench coding agents: trajectories live on S3 / Hugging Face (not reachable from the build sandbox). Download with the `swe-bench/experiments` log tooling, then add a loader.
8. ⬜ Guard: risk tiers per tool (strict for payments and external sends), and a live agent run with `confirm` mode.
