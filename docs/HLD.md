# TraceEdge — High-Level Design, Architecture Review and Product Assessment

**Status:** Draft for sign-off · **Version:** 0.2-HLD (Assurance Loop) · **Date:** 2026-12-08
**Scope:** Target architecture for TraceEdge from prototype to a defensible final-year project with a credible production path. No implementation code is part of this document.
**Requirements:** [PRD](PRD.md) · **Implementation:** [LLD](LLD.md) · [DB design](DB_DESIGN.md) · [Tech stack](TECH_STACK.md) · **Decisions:** [ADR log](ADR.md) · **External sources:** [SOURCES.md](SOURCES.md) · **Project index:** [README](../README.md)

**Authoritative diagram:** [TraceEdge target HLD (interactive HTML)](../.archify/architecture-traceedge-hld-20261208-071528/traceedge-hld.html). Automated gates pass; visually inspected at 1440×900 and 2048×1320 after repair (7 crossings reduced to 1 minor crossing).

---

## 0. Executive position

TraceEdge should not be positioned as "another LLM observability tool." Tracing is a solved substrate. The defensible claim is:

> An agent's success claim is admissible only when an independent, environment-derived artifact supports it.
>
> **Product direction (CR-005): Assurance Loop — every agent incident becomes a signed regression test and an auditable assurance certificate.**

Everything in this design serves that claim: immutable evidence, a side-effect-free outcome contract, a verifier with its own identity, counterfactual replay, an **Incident-to-Regression Compiler**, and a **signed Assurance Certificate**.

This distinguishes TraceEdge from Langfuse/LangSmith/Arize Phoenix: those systems observe *what the agent said and did*; TraceEdge adjudicates *whether the claim was true*, turns the failure into a regression test, and certifies the release decision.

---

## 1. Review of the current (prototype) architecture

| Area | Current decision | Assessment | Required change |
|---|---|---|---|
| Event schema | Custom `AgentEvent` Pydantic model | Fine for a week-one prototype. Long-term it forks the ecosystem and costs interoperability credit. | Emit **OTel GenAI semantic conventions**; keep TraceEdge-specific attributes under `traceedge.*`. Retain the custom model only as a normalized internal view. |
| Ingestion | Collector writes directly to SQLite | No backpressure, single writer, no durable buffer, no replay of raw input. | Collector → Redpanda/Kafka → processing workers. SQLite stays in local dev mode only. |
| Claim detection | Keyword match on response text | Trivially gamed; uncontrolled false positives/negatives. | Structured claim first, entailment parser second, keyword as a reported **baseline**. |
| Ground truth | `task_id in environment.tasks` | Does not model partial effects, cross-system state, or contract drift. | Versioned **Outcome Contract DSL** with read-only probes and state diffs. |
| Replay | "Reconstruct executions" (undefined) | LLM non-determinism makes live re-run irreproducible. | **Cassette** (deterministic inputs/outputs/clock/RNG) + **counterfactual replay** changing one variable. |
| Verifier | Same process/credentials as agent | Ground truth is not credible if the verifier shares the agent's trust domain and write privileges. | Separate read-only identity, separate network policy, explicit trust boundary. |
| Evaluation storage | Result written inline | Cannot re-evaluate old traces when the evaluator improves. | Raw events immutable + WORM; evaluation is a **versioned derived view** (`contract_version`, `evaluator_version`, `model_version`). |
| Security | Deferred ("add redaction later") | Traces are an exfiltration channel: prompt injection → tool payload → permanent evidence. | Deny-by-default redaction at **SDK and Collector**, envelope encryption, tenant isolation from day one. |
| Concurrency | Synchronous prototype | Async context propagation and nested spans will break silently. | `contextvars` + OTel context, explicit span lifecycle, idempotent consumers. |
| Dashboard | Planned early | Lowest-defensibility component; consumes time without strengthening the thesis. | Last, read-only, investigation-oriented. |

**What is genuinely good in the current plan and must be preserved:** framework-agnostic core, adapters outside core, environment as oracle instead of LLM-as-judge, `src/` layout, tests before features, and the instinct to prove one vertical slice first. Those are the right calls.

---

## 2. Challenges

### Technical
- **The oracle problem is open-ended.** "Done" is domain-specific. A generic verifier cannot know that a payment succeeded but the order record is missing. This is why the contract DSL, not the evaluator, is the core artifact.
- **Partial effects.** Success is rarely boolean. Created-but-unassigned, charged-but-not-recorded, duplicated effects, and silent 4xx responses all need graded verdicts.
- **Non-determinism.** Without cassettes, replay proves nothing. With cassettes, you must still prove the cassette is complete (every input the agent saw is recorded).
- **Contract drift.** Application schemas change. A stale contract produces confident wrong verdicts — worse than no verdict.
- **Evidence poisoning.** Agent-controlled payloads can contain forged "success" artifacts or injected secrets. Evidence must be signed by the collector, never trusted from the agent.
- **Context propagation.** Nested async tool calls must inherit the right parent span or the causal graph is wrong and attribution fails.
- **Scale of evaluation.** Every trace potentially needs probes against live environments. Naively this is unbounded load on the very systems under test.

### Research
- Need to show novelty against OTel GenAI semconv, Langfuse/LangSmith, and agent-failure taxonomies (MAST, TRAIL). Literature review must state precisely what they measure and what they do not.
- Need statistically defensible results: confidence intervals, paired tests, ablations — not a 20-scenario demo with a headline percentage.
- Reproducibility manifest (seed, versions, container digest, contract hashes) must ship with results.

### Product / commercial
- Buyers already have tracing. The pitch must be a **decision gate**, not a dashboard: "fail the release when the agent's claim is unsupported."
- Adoption cost must be near-zero: one decorator / one OTel exporter, local mode with no infrastructure.
- Ground truth requires access to the target environment — a sensitive ask in real enterprises. On-prem and read-only verifier identity are prerequisites, not features.

### Organizational (for a final-year project)
- Scope creep is the main risk: tracing, attribution, injection, replay, benchmark and dashboard all at once. Each phase needs a measurable exit criterion.
- Single-developer bus factor: everything must be reproducible from a manifest and documented in ADRs.

---

## 3. Sellability assessment

**Primary ICP:** platform/ML-engineering teams shipping autonomous agents into workflows with real side effects (tickets, payments, bookings, CRM writes). Secondary: eval/QA teams, engineering managers and academic agent researchers. Audit-heavy industries are the highest-value wedge because they already need evidence trails.

**Wedge product:** *Assurance Gate* — a CI/release check that ingests a trace bundle and an outcome contract, returns a signed verdict, **compiles the incident into a regression case**, and issues an **Assurance Certificate**. This is sellable because it attaches to an existing pipeline instead of replacing an observability vendor.

**Value proposition:** fewer false "success" releases, shorter incident MTTR, automatic regression coverage from real failures, reproducible benchmark results, and audit-grade evidence that a claim was checked against reality.

**Differentiation:**

| Capability | OTel / Langfuse / LangSmith | TraceEdge |
|---|---|---|
| Trace and span capture | Yes | Via OTel (no reinvention) |
| Claim vs ground truth | Mostly self-reported / LLM-judge | Environment-derived, read-only verifier |
| Side-effect-free outcome contracts | No | First-class, versioned |
| Counterfactual replay with fault injection | Limited | Core feature |
| Signed evidence / chain of custody | Not a design goal | Designed in |
| Incident → regression test | Manual eval authoring | Automatic compiler |
| Release assurance certificate | No | Signed, reproducible |

**Business models:** OSS SDK + hosted control plane; enterprise on-prem/air-gapped license; benchmark corpus and conformance certification. For the final-year context, "sellability" is demonstrated by design-partner adoption and a reproducible public benchmark, not by revenue.

**What would kill it:** OTel or a major vendor adding native outcome contracts; contracts proving too costly to author per workflow; adoption requiring infrastructure the buyer doesn't have; no real-framework coverage beyond a toy agent. Mitigations: keep contracts small and portable, local mode with zero infra, adapters for at least one real LLM framework, and publish the benchmark openly to create a network effect around the corpus rather than the code.

---

## 4. Reliability issues of TraceEdge itself

| Failure mode | Symptom | Mitigation / target |
|---|---|---|
| Collector drop or biased tail sampling | Missing spans → wrong verdict | At-least-once delivery, mandatory evaluation sample, dropped-event counter. Ingest completeness ≥ 99.9%. |
| Evidence poisoning | Agent payload contains forged success or secrets | Collector-signed evidence, hash chain, never trust agent-supplied success flag. |
| Contract drift | Confident wrong verdict after app schema change | Pin contract version per evaluation, conformance tests, contract change review. |
| Verifier probe causes side effects | Verification mutates the system under test | Read-only identity, dry-run probes, probe budget, audited allowlist. Zero writes from verifier. |
| Evaluator/parser version change | Verdict drift across runs | Pin `evaluator_version` and `model_version`; shadow-mode A/B before promotion; reprocess history. |
| Replay divergence | Counterfactual result not reproducible | Cassette completeness check, frozen clock, seeded RNG, environment snapshot; replay-fidelity metric. |
| Multi-tenant leakage | Tenant A reads tenant B evidence | Row-level security, per-tenant keys, signed short-lived blob URLs; negative authorization test in CI. |
| Alert fatigue | False positives ignored | Calibrated confidence threshold, FPR target ≤ 5%, triage UI with evidence, not just verdict. |
| Cardinality blowup | Hot store slow/expensive | Partition by tenant + day, TTL tiering, sampling of high-volume non-evaluation spans. |
| Clock skew | Wrong ordering/durations | OTel timestamps, NTP, monotonic duration measurement, collector-ingest fallback timestamp. |
| Debugger has no debugger | Cannot diagnose TraceEdge incidents | Self-telemetry for all pipeline stages, SLO dashboards, dead-letter queue inspection. |

**SLO starting points (to be measured, not claimed):** p95 ingest-to-verdict < 5 s at 10k events/s/tenant; control-plane availability 99.5%; ingest survives a 30-minute worker outage via durable queue; full 7-day reprocess within 4 hours.

---

## 5. System design

### 5.1 Principles
1. **OTel is the substrate; contracts are the product.**
2. **Raw is immutable; evaluation is derived and versioned.**
3. **Judge parses the claim; the environment decides the truth.**
4. **Verifier is a separate, least-privilege identity.**
5. **Replay is cassette-based and counterfactual, not a live re-run.**
6. **Core imports no framework SDK** — enforced by a CI test.
7. **Every failure becomes a regression case** — the compiler closes the loop.
8. **Every release decision is signed and auditable** — certificate over score.

### 5.2 Component responsibilities
- **SDK:** OTel span/event emission, `contextvars` propagation, client-side redaction, optional structured claim emission. Framework adapters live outside `core/`.
- **OTel Collector:** receiver, deny-by-default redaction, batching, tail sampling, resource attributes, multi-exporter fanout.
- **Durable log (Redpanda):** at-least-once buffer, replayable raw stream, decoupling ingest from processing.
- **Processing workers:** validation, normalization, schema-version stamping, dedup, enrichment; write to ClickHouse and S3.
- **ClickHouse:** hot trace/span queries. **S3 WORM:** immutable raw events and evidence blobs, content-addressed (SHA-256). **PostgreSQL:** contracts, scenarios, evaluations, RBAC.
- **Verifier:** read-only probes against target environment under its own identity.
- **Evaluation service:** claim extraction → contract resolution → probes → state diff → versioned verdict with confidence and evidence hashes.
- **Attribution engine:** maps verdict + trace DAG to a taxonomy (tool / planning / verification / recovery / hallucinated effect / state corruption) with cited evidence.
- **Replay engine:** cassette record/playback, environment snapshots, typed fault injection, one-variable counterfactual runs, recovery-strategy comparison.
- **Incident-to-Regression Compiler:** converts a verified verdict + trace + cassette into a regression case (scenario, contract, expected classification, pytest stub).
- **Assurance service:** re-runs the regression suite across agent versions, computes metrics, signs an Assurance Certificate, and implements the CI gate.
- **External benchmark adapter:** loads JSONL cases from τ-bench/BFCL/AgentDojo/xLAM-compatible formats, compiles goal states into contracts and compares verdicts with benchmark labels.
- **Local model parser:** Ollama-backed claim parser (`qwen2.5:0.5b`) with keyword fallback; no data egress.
- **Query API + dashboard:** read-only investigation surface; no write path for agents.

### 5.3 Evaluation pipeline (compact view)

```mermaid
flowchart LR
  T[Trace bundle] --> C[Claim extractor\nstructured > entailment > keyword]
  E[Outcome contract\nversioned · read-only] --> V[Verifier probes]
  V --> ENV[(Target environment)]
  ENV --> S[State diff / evidence]
  C --> J[Evaluator]
  S --> J
  J --> R[Versioned verdict\n+ confidence + evidence hashes]
  R --> A[Attribution\ntrace DAG + taxonomy]
  A --> P[Counterfactual replay\ncassette + one variable changed]
  R --> G[Incident-to-Regression Compiler\nscenario + contract + pytest]
  G --> S2[Assurance Gate\nre-run across versions]
  S2 --> CERT[Signed Assurance Certificate\nevidence + versions + metrics]
```

The interactive HLD diagram is the authoritative component/deployment view; this Mermaid is only a quick reader for the verification path.

### 5.4 Deployment modes
- **Local/dev:** single process, SQLite, file cassette, no network — the prototype mode.
- **On-prem/air-gapped:** containers, Kafka + ClickHouse + S3-compatible store, zero egress, KMS/HSM, SBOM and signed artifacts.
- **Managed:** multi-tenant, row-level security, BYOK, per-tenant quotas.

### 5.5 External benchmark compatibility and local models
Public benchmarks are discovered through their **GitHub repositories** (sierra-research/tau-bench, sierra-research/tau2-bench, ShishirPatil/gorilla/BFCL, ethz-spylab/agentdojo, THUDM/AgentBench) and their arXiv papers; Hugging Face Hub is only a distribution mirror. Full curated list with licenses: [docs/SOURCES.md](SOURCES.md). These are license-aware inputs, not code to copy. A normalized JSONL case carries `final_state`, `goal_state`, `claim` and `benchmark_success`. The goal state is compiled into a TraceEdge contract, so the same oracle mechanism works on external tasks and on local incidents. A local Ollama parser classifies claims without egress; structured claims remain preferred.
Current experiment: 12 synthetic format-compatible cases, 100% label agreement with both baseline and `qwen2.5:0.5b`. These are simulations, not official leaderboard scores. Future fine-tuning (licensed corpus → SFT/LoRA small model → held-out re-benchmark) is a post-stabilization roadmap item (ADR-010).

### 5.6 ADR summary
- **ADR-001** Adopt OTel Collector and GenAI semconv as the ingestion substrate.
- **ADR-002** Outcome contracts are first-class, versioned, side-effect-free artifacts.
- **ADR-003** Environment is the oracle; LLM judge only parses claims.
- **ADR-004** Immutable raw events + derived evaluation views enable reprocessing.
- **ADR-005** Cassette + counterfactual replay; no live re-run claims.
- **ADR-006** Verifier identity isolated from agent identity.
- **ADR-007** Dashboard last, read-only.
- **ADR-008** Incidents are automatically compiled into regression cases.
- **ADR-009** Release decisions are signed Assurance Certificates, not scores.
- **ADR-010** External benchmarks are ingested through a normalized adapter; local models parse claims only, never truth.

---

## 6. Roadmap with exit criteria

| Phase | Exit criterion |
|---|---|
| P0 Vertical slice (Dec 2026) | **Done** — OTel-instrumented agent; false-success detected; cassette replay; 43 tests pass. |
| P1 Assurance Loop core (Jan 2027) | **Done** — contract DSL v1; incident → regression case; LangGraph adapter; 20 scenarios (TPR 1.0, FPR 0.0). |
| P2 Attribution + injection + certificate (Feb 2027) | **Done** — taxonomy v1 with cited spans; 7 typed faults; counterfactual flip; signed certificate + CLI. |
| P3 Scale hardening (Mar 2027) | **Done** — live stack (collector, Redpanda, ClickHouse, Postgres, SeaweedFS); ClickHouse roundtrip and service reachability verified. |
| P4 Experiments + paper (Apr 2027) | 50+ scenarios, ablations, CIs, reproducibility manifest, draft paper with RQ1–RQ6. |
| P5 Dashboard + release (May 2027) | Read-only trace viewer, docs, SDK 0.2, design-partner feedback. |
| P7 Fine-tuning (future, not committed) | Licensed normalized corpus, small-model LoRA/QLoRA, held-out re-benchmark, reproducibility manifest. |

---

## 7. Open decisions to close before implementation

1. Contract DSL form: declarative YAML vs restricted Python vs WASM sandbox.
2. Claim-parser model: local small model vs hosted LLM; air-gap requirement decides this.
3. Sampling policy: which spans are always retained for evaluation.
4. Evidence retention and legal-hold policy.
5. When to introduce multi-tenancy (recommend: schema-ready now, enforcement in P3).
6. Certificate format: JSON + HMAC signature, portable across CI systems.
6. Benchmark corpus licensing and contribution model.

**Sign-off needed:** accept ADR-001/002/003 and the HLD diagram; then implementation can start at P0 without re-litigating architecture.
