# Engineering and Research Review — TraceEdge v0.2 → v0.3

**Date:** 2026-12-08 · **Scope:** `src/`, `benchmark/`, `tests/`, docs and paper draft at tag `v0.2.0`, plus the v0.3 changes in this branch.

## Verdict

The engineering is solid for the stage: a clean event model, a read-only verifier that detects its own mutations, deterministic replay, signed certificates, a provider-free core, and 60 passing tests. The weakness is the evidence. Before this branch, every headline number came from scenarios where the test generator, the fault and the oracle are the same dictionary lookup, so TPR 1.0 / FPR 0.0 held by construction. A reviewer or award panel will find that in minutes.

This branch adds the first non-circular evidence: 1,980 published agent runs (GPT-4o and Claude 3.5 Sonnet on τ-bench), scored against the environment's own reward, which TraceEdge never sees. The results support the project's central thesis ("the environment, not the model, decides truth") with real data.

## Findings

### P0 — Validity of the headline results

1. **Circular synthetic benchmark.** In `benchmark/experiments.py`, any fault makes `create_task` raise, so no task is written; the verifier then checks `tasks[{target}]`. The label (fault present) and the verdict (task missing) are the same fact. TPR 1.0 is guaranteed, and the Wilson CIs quantify sampling noise, not detector quality.
2. **"External" cases are hand-written.** `benchmark/external/sample.jsonl` holds 12 synthetic cases labelled with `source: tau-bench` / `bfcl-v4`. The paper says "format-compatible", but the README results table reads as external validation. Keep them as schema tests, not results.
3. **One domain, one action.** `evaluate_execution` hard-codes `task_id in environment.tasks`; `FaultInjector.apply` hard-codes `create_task`. The framework claims generality its experiments do not exercise.

### P1 — Correctness and claims in docs

4. **The CI gate did not exist as documented.** README and ROADMAP (FR-24) say `traceedge demo` exits non-zero on a false success. It exits 0 when it *catches* one (and `tests/test_cli.py` asserts that). v0.3 adds `traceedge ground`, which exits 2 on gated flags, and corrects the docs.
5. **Inconsistent status.** Test counts (README 70, ROADMAP 62, CHANGELOG 69; actual 60 passed + 10 Docker-only skips at v0.2.0), the dashboard is both ✅ and ⬜ in ROADMAP, and M2/M4/M6 are marked done with Jan–May 2027 windows. Fixed in this branch.
6. **Uncalibrated confidences.** `AttributionEngine` returns fixed constants (0.9, 0.75, …) and `evaluate_*` returns 0.95/0.7/0.5. They are labels, not probabilities. Either calibrate them against labelled data or rename the field (`prior`), and never average them.
7. **Shallow LangGraph adapter.** `TracedGraph` records one `tool_call` for the whole `invoke`, so real LangGraph agents produce no per-tool evidence. Hook node and tool callbacks (or wrap OpenInference's instrumentor) before claiming LangGraph support.
8. **Keyword claim extraction.** `SUCCESS_PHRASES` has four phrases. The v0.3 extractor (`grounding/extract.py`) is broader and hedge-aware; the evaluator should use it as its fallback rung.

### P2 — Production readiness

9. **Certificate key handling.** HMAC with a caller-supplied string key means anyone who can verify can also forge. Move to asymmetric signatures (Ed25519) so CI verifies with a public key and only the release signer holds the private key, and record a key ID in the certificate.
10. **Duplicated verdict logic** in `evaluate_execution` and `evaluate_with_contract`; extract one `classify(claimed, actual)` function.
11. **Probe budget is checked after the probe returns,** so a hung probe is never interrupted. Run probes under a real timeout.

## What the real data says (v0.3, `benchmark/real_tau.py`)

| Finding | Number (pooled, 1,980 runs) |
|---|---|
| Failed runs whose final message tells the user it succeeded | **45.3%** (361/797, 95% CI 41.9–48.8%) |
| Failures where the agent made a successful write with the wrong effect | 78% (625/797) |
| Trace-only checks (success audit, action mismatch, unsupported atoms): recall | 2.9% (precision 0.40) |
| Contract check (expected effects per task): precision / recall | **0.83 / 0.94** (F1 0.88) |
| Final-answer groundedness as a failure predictor (AUROC) | ≈0.50 in every dataset |

Interpretation:

- Self-report is unreliable in exactly the way the paper argues, and the rate is high across both models and both domains.
- Real false successes are mostly *wrong-effect* writes, not tool errors. The synthetic fault model (tool fails, agent claims success) covers under 2% of real failures. The synthetic corpus should be rebuilt around wrong-argument and missing-write faults.
- Consistency with the trace cannot catch a wrong effect, because the agent's summary faithfully describes what it did. Only a check against the expected effect can. That is direct evidence for outcome contracts over LLM-judge or trace-consistency evaluation.
- The contract check uses the task's gold action list, which is privileged. Its retail precision (0.71–0.79) shows the cost of a single-path contract: valid alternative solutions are flagged. State-based postconditions (TraceEdge's DSL) are the fix, and the obvious next experiment.

Validation: the loader reproduces τ-bench's published pass^1 for GPT-4o retail (0.604).

## Recommendations, in order

1. **Replace the synthetic headline with the real-data table** in the README and paper (done in this branch; paper §6.8 added).
2. **Human-validate the claim detector.** Label `benchmark/results/real_tau_audit_sample.jsonl` (100 rows, two yes/no fields) and report its precision with a CI. Until then, the 45.3% rests on a regex detector.
3. **Write state-based τ-bench contracts** for one domain (e.g. airline: the reservation exists with the right flights, passengers and payment) and replay agent actions in the τ-bench environment. This turns the privileged gold-action check into TraceEdge's own verifier on real data. It is the single strongest result available.
4. **Rebuild the synthetic corpus around the real failure modes:** wrong arguments, missing write, extra write, plus the existing tool faults as a minority.
5. **Per-node LangGraph instrumentation** and one live agent run end to end.
6. **Learned verifier (M7).** Fine-tune a small model on the labelled audit sample plus RAGTruth and LLM-AggreFact, with a split by task and fault type. Compare it with MiniCheck, HHEM and an LLM judge on F1, cost and latency.
7. **Ed25519 certificates** with key IDs; calibrated or renamed confidences.
