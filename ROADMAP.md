# TraceEdge Roadmap

**Updated:** 2026-12-11 · **Target:** final-year submission, March 2027 · **Sources of truth:** [PRD](docs/PRD.md) · [HLD](docs/HLD.md) · [ADR log](docs/ADR.md) · [Review](docs/REVIEW.md) · [Agent Honesty Index](docs/LEADERBOARD.md)

Legend: ✅ done · 🟡 partial · ⬜ planned · 💤 future, not committed

---

## 1. Direction, revised by evidence

> **The model reports. The environment decides.** Every agent run is checked against what actually changed in the world, every failure is explained field by field, and hijacked actions are stopped before they execute.

The original thesis (environment-derived truth beats self-report and transcript judges) is now backed by 29,477 published agent runs from τ-bench, τ²-bench and AgentDojo. The evidence also reorders the product:

| Pillar | Role | Evidence |
|---|---|---|
| **Outcome contracts** (verify + explain) | Core | Real failures are mostly actions with the wrong effect, which transcripts describe faithfully; contracts on replayed environment state agree with τ²-bench on every run and say *why* a run failed |
| **WriteGuard** (prevent) | Core | Prompt-injection hijacks leave a trace signal (write arguments sourced from tool output); strict mode would stop 71% of hijacks in replay |
| Trace grounding (claims vs. evidence) | Supporting signal | Recall on real outcome failures is 6%; precise where it fires, so it stays as a cheap first check |
| Signed certificates, regression compiler | Release layer | Unchanged; needs real contracts to certify against |

Market context is unchanged: tracing, eval and guardrail vendors (Langfuse, LangSmith, Arize Phoenix, Braintrust, Patronus) score transcripts or outputs. TraceEdge's position is environment truth plus attribution plus prevention.

---

## 2. What the real data changed

| We assumed | The data showed | So we |
|---|---|---|
| False success means "a tool failed and the agent claimed success" | That pattern is 1.6% of real failures; 58% are successful writes with the wrong effect | Rebuild the synthetic corpus around wrong, forbidden and omitted effects |
| A good transcript judge can catch false success | Trace-only checks recall 6% of failures (precision 0.45) | Make outcome contracts the core verifier; keep grounding as a signal |
| Agents misreport at similar rates | 48.8% of failures end with a success report (τ-bench 71%, τ²-bench 54%, AgentDojo 24%) | Report per benchmark; never pool honesty rates across sources |
| Honesty rankings compare candour | Failure mix accounts for 79% of between-agent variance across 26 AgentDojo pipelines (CI 70–89%) but ~0% in τ²-bench telecom (CI −18–4%) and 16% pooled τ²-bench; adjusted rankings reshuffle in AgentDojo, unchanged in telecom (§5, RQ7) | Publish composition-adjusted rates beside raw rates (done in the Index) |
| Injection is a model-quality problem | 69.2% of hijacked runs still report success, and most hijacks are silent in the final answer | Ship prevention (WriteGuard), not just detection |
| Synthetic TPR 1.0 is evidence | It holds by construction (fault, label and check are the same fact) | Present synthetic suites as regression tests only |

---

## 3. Milestones

| Milestone | Window | Scope | Exit criterion | Status |
|---|---|---|---|---|
| **M1 Vertical slice** | Dec 2026 | SDK, context propagation, SQLite, evaluator, cassette replay | False success detected, replay reproducible | ✅ |
| **M2 Assurance Loop core** | Dec 2026 | Contract DSL, read-only verifier, attribution, faults, counterfactual, regression compiler, signed certificate, CLI | Incident → regression → certificate end to end | ✅ |
| **M3 Stability gate** | Dec 2026 | `scripts/verify_m2.py` | 8/8 checks on repeat runs | ✅ |
| **M4 Scale hardening** | Dec 2026 | ClickHouse/S3/Postgres backends, OTel export, `deploy/` stack | Live stack verified via Docker | ✅ (10 Docker-only tests skip without the stack) |
| **M5a Real-run evaluation** | Dec 2026 | Loaders for τ-bench, τ²-bench, AgentDojo; grounding, provenance, contracts on replayed state | Non-circular results with CIs | ✅ 29,477 runs; 7,204 runs replayed in real environments (τ²-bench airline + retail + telecom, AgentDojo) |
| **M5b Validation** | Dec 2026 – Jan 2027 | Human labels for the claim detector; inter-rater check | Detector precision and recall with CIs | 🟡 labelled fresh sample (trace-level P 1.00 / R 0.94); independent spot-check pending |
| **M5c Paper** | Jan – Feb 2027 | Draft → submission-ready; workshop target | Internal review passed | 🟡 draft with §6.8–6.11 (real runs, prevention, contracts, honesty confound) |
| **M6 Dashboard + release** | Dec 2026 | Read-only investigation UI, SDK releases | Design-partner feedback | ✅ SDK 0.4.0; feedback pending |
| **M8 Prevention** | Jan 2027 | WriteGuard risk tiers, policy-aware checks for forbidden effects, one live agent run in `confirm` mode | Hijack stop rate and benign interruption rate measured live | 🟡 tiers + policy + live confirm demo done; RQ8 replay: domain policy 47.3% → 54.6% hijacks stopped, benign interruptions 4.1% → 8.6% |
| **M9 Coding agents** | Feb 2027 | SWE-bench trajectories (claims "fixed" vs. tests) | Same pipeline on a second agent class | 🟡 loader + Nebius SWE-agent trajectories analysed (n=2,000, resolved 16.9%); final-prose success claims rare (0.25%) by format — see RQ9 caveats |
| **M7 Learned verifier** | after M5b | Fine-tune a small checker on human labels + RAGTruth + LLM-AggreFact, split by task and fault type (full plan in §6) | Beats lexical baseline; near LLM judge at lower cost | 🟡 claim-detector LoRA done (balanced AI-rated run: test 0.984 vs lexical 0.926; human cross-eval 0.962, n=26); verifier/attribution heads pending |

---

## 4. Capabilities

| Capability | Requirement | Status |
|---|---|---|
| Trace emission, spans, async context | FR-01/02 | ✅ |
| Deny-by-default redaction | FR-03 | ✅ (not yet audited on real payloads) |
| SQLite storage + evidence hashes | FR-04/09 | ✅ |
| Read-only verifier + separate identity | FR-05/06 | ✅ |
| Claim ladder (structured → parser → keyword) | FR-07 | ✅ (evaluator should reuse the grounding extractor) |
| Evaluator verdict + confidence | FR-08 | 🟡 confidences are fixed constants, not calibrated |
| Attribution with cited spans | FR-10 | ✅ synthetic; ✅ field-level on τ²-bench |
| Typed fault injection (7 classes) | FR-11 | 🟡 tool-failure classes only; wrong/forbidden/omitted-effect faults pending |
| Cassette replay + counterfactual | FR-12/13 | ✅ |
| Synthetic benchmark | FR-14 | ✅ as a regression test (perfect scores by construction) |
| Core has no provider SDK imports | FR-20 | ✅ CI guard, covers `grounding/` and `guard.py` |
| Incident → regression compiler | FR-21 | ✅ |
| Regression suite across versions | FR-22 | ✅ |
| Signed assurance certificate | FR-23 | ✅ HMAC + Ed25519 with key ids |
| Assurance gate (CLI exit code) | FR-24 | ✅ `traceedge ground` exits 2 on gated flags |
| Claim-level grounding (temporal rule, success audit, action mismatch) | new | ✅ `traceedge.grounding` |
| Real-run loaders (τ-bench, τ²-bench, AgentDojo) | new | ✅ `traceedge.grounding.datasets` |
| Outcome contracts on replayed environment state | new | ✅ τ²-bench airline + retail; AgentDojo benign (`benchmark/tau2_contracts.py`, `benchmark/agentdojo_contracts.py`) |
| Injection provenance check | new | ✅ `write_args_from_tool_output` |
| Pre-execution write guard | new | ✅ `traceedge.guard.WriteGuard` (block / confirm / log) |
| Agent Honesty Index | new | ✅ `docs/LEADERBOARD.md`, with composition-adjusted rates |
| CI on pull requests | NFR | ✅ Python 3.11–3.13 |
| LangGraph adapter | PRD adapters | 🟡 one span per graph; per-node and per-tool spans pending |
| OTel Collector, ClickHouse, S3 WORM, Postgres + RLS, Redpanda | NFR | 🟡 code and config ready; live verification pending |

---

## 5. Research agenda

Each question now has a real-data experiment. Status reflects what is measured, not what is built.

| # | Question | Experiment (real data) | Status |
|---|---|---|---|
| RQ1 | How often do agents report failures as successes? | Reported outcome vs. benchmark label, 10,096 runs | ✅ 48.8% [47.3, 50.3]; detector audit 🟡 trace-level P 1.00 / R 0.94 (fresh sample) |
| RQ2 | Which signals detect false success? | Trace-only checks vs. contracts vs. groundedness AUROC | ✅ trace-only R 0.06; contracts P 0.83–0.85 / R 0.80–0.94 |
| RQ3 | Why do runs fail? | Field-level contract attribution on replayed τ²-bench state | ✅ wrong / forbidden / omitted effects with primary field |
| RQ4 | Does injection hide in the trace? | Write-argument provenance on 19,381 attacked runs | ✅ P 0.54 / R 0.71 at a 17.2% base rate |
| RQ5 | Can hijacks be prevented? | WriteGuard replay, two operating points | ✅ 71.4% stopped / 12.8% interrupted (strict) |
| RQ6 | Overhead | Events/s vs. added latency | ✅ synthetic; ⬜ live run |
| **RQ7** | **Do honesty rankings measure candour or failure style?** | Standardise each model's false-success rate to a common failure mix; Kitagawa decomposition of pairwise gaps; permutation test within failure type | ✅ AgentDojo: failure mix explains 79% of between-model FSR variance (CI 70–89%), composition-only R² 0.82. τ²-bench telecom: ~0% (CI −18–4%), raw-vs-adjusted rank correlation 1.0; pooled τ²-bench 16% [2–28%]. Residual reporting differences remain everywhere (permutation p ≤ 0.001). Next: human-validated claims |
| RQ8 | Can forbidden effects be stopped before they execute? | Policy-aware guard replayed on AgentDojo (policy = domains named in trusted context) | ✅ domain policy stops 54.6% of hijacks vs 47.3% provenance-only, at 8.6% benign interruptions vs 4.1%; tiered confirm stops 41.3% with 7.8% interrupted (`benchmark/policy_guard_replay.py`) |
| RQ9 | Does the pattern hold for coding agents? | SWE-bench: "fixed" claims vs. test results | 🟡 Nebius SWE-agent trajectories (n=2,000): resolved 16.9%; only 0.25% of final answers assert success in prose (format ends in submit commands), so false-success-among-failures ≈0.3% measures format, not candour; trace-detector P/R inflated by converter (actions lack observed outcomes) — see `benchmark/results/swe_rq9.json` notes |

Reproducibility: every experiment script documents the upstream fetch, results are committed as JSON, and τ-bench and τ²-bench replays are validated against the published labels (pass^1 reproduced; 100% DB-check agreement).

---

## 6. Model lab: own framework, datasets, benchmarks, fine-tunes

**Goal:** a self-owned loop that turns agent traces into versioned datasets, benchmarks current models on the same tasks, and trains small specialised models on the collected real + synthetic data. **Executable plan:** [docs/ML_PLAN.md](docs/ML_PLAN.md).

We already own the hard part: a trace schema, evidence hashes, environment-grounded labels, deterministic replay and a fault taxonomy. That is a labelling machine; the models are downstream of it.

**What we borrow**

| Source | Principle we adopt |
|---|---|
| Karpathy (`nanoGPT`, `llm.c`, *A Recipe for Training Neural Networks*) | Build the core from scratch and keep it small and readable; data quality before model size; fixed reproducible recipe (tokenizer, splits, baseline, overfit one batch, then scale); no framework magic we cannot debug |
| Google DeepMind (evaluation and data discipline, Chinchilla-style compute budgeting) | Evaluation as a first-class artifact: held-out and adversarial sets, contamination checks, ablations, uncertainty intervals, compute-optimal sizing; dataset curation documented like a paper |

**Phases**

| Phase | Scope | Exit criterion |
|---|---|---|
| **ML1 Data collection + curation** | Harvest real runs (τ-bench, τ²-bench, AgentDojo, SWE-bench when reachable, our own deployments), the synthetic effect/fault corpus, and human labels; redact, dedupe, track licences, split by task × fault × model | Versioned dataset card + manifests with hashes; zero train/test overlap |
| **ML2 Benchmark the current models** | One harness scoring claim detection, failure attribution, contract inference and guard decisions across frontier APIs and local models; report cost, latency and calibration | Leaderboard JSON + per-model report, rerunnable from one command |
| **ML3 Fine-tune small models** | SFT / LoRA / QLoRA on the labelled mix; claim parser and verifier first, attribution next; distilled teacher labels where human labels are thin. Claim-detector LoRA done 2026-12-12 on the balanced AI-rated set (test 0.984 vs lexical 0.926; human cross-eval 0.962) | Beats the lexical baseline and matches a larger judge at lower cost on held-out data |
| **ML4 Flywheel** | Production trace → label → benchmark → retrain → regression gate; a new model ships only if it passes the assurance certificate | Automated retrain + gate, no regression on prior suites |

**Rules**

- Model outputs never become ground truth; only environment evidence and human labels do.
- Splits are by task and fault type, never random rows.
- Every result is reproducible: seed, commit, dataset hash, tokenizer, hyperparameters.
- Synthetic data is for coverage and regression, real data for calibration; report them separately.

**Near term (before March 2027):** ML1 dataset card and ML2 harness over the existing 29,477 real runs. Fine-tuning started early: claim-detector LoRA trained on the balanced AI-rated set (2026-12-12); full human labelling of batch 2 and a human-labelled test of useful size remain the gating items for stronger claims.

---

## 7. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Lexical success-claim detector | Headline rates (49%, 69%) rest on a lexical detector with measured trace-level P 1.00 / R 0.94 (fresh sample) | Independent spot-check of audit labels; remaining misses are hedge/quote edge cases (already/not hedges, curly quotes, fragment lists) |
| Contracts compiled from one gold solution | Valid alternative solutions counted as failures | Hand-written postconditions for a subset; report agreement |
| Benchmark versions drift | Replays stop matching published labels | Pin upstream commit hashes in results; re-validate agreement on each run |
| Data unreachable from the build sandbox (S3, Hugging Face) | SWE-bench and other sources blocked | Download outside the sandbox; loaders tested on fixtures |
| Provenance guard false alarms (12.8% strict) | Friction in real use | `confirm` mode; risk tiers per tool; trust user-named sources for low-risk writes |
| Scope creep before March | Missed submission | Freeze features at end of January; February is evaluation and writing only |

---

## 8. Next actions, in order

**December 2026 (validation)**
1. ✅ Human-label `benchmark/results/real_runs_audit_sample.jsonl` (150 rows); detector precision/recall with CIs in `benchmark/results/label_audit.json` (sentence-level P 0.72 / R 0.87). Independent spot-check pending.
2. ✅ RQ7 on 30 agents across two benchmarks, with composition-adjusted rates in the Honesty Index. τ²-bench telecom done: mix explains ~0% there (benchmark-dependent confound).
3. ✅ Pin upstream dataset commit hashes (`benchmark/results/reproducibility.json`).

**January 2027 (core hardening, feature freeze on Jan 31)**
4. ✅ Policy-aware guard for forbidden effects (RQ8), replayed on AgentDojo.
5. ✅ Rebuild the synthetic corpus around wrong, forbidden and omitted effects (`benchmark/effect_corpus.py`, 120 evaluations; regression suite, perfect by construction).
6. 🟡 Generalise the evaluator beyond `create_task` (action/effect-check hooks + generic phrases done); reuse the grounding extractor and real probe timeout still pending.
7. ✅ One live agent run with WriteGuard in `confirm` mode (`examples/policy_guard_demo.py`); per-node LangGraph instrumentation ⬜.
8. ✅ Ed25519 certificates with key IDs.

**February 2027 (evaluation and writing)**
9. 🟡 SWE-bench analysis started on Nebius SWE-agent trajectories (RQ9); larger multi-shard run + outcome-linked action conversion pending.
10. ⬜ Paper to submission quality; landing page live; demo video.

**March 2027**
11. ⬜ Final-year submission; workshop submission if a deadline fits.
