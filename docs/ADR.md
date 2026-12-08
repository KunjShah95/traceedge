# TraceEdge — Architecture Decision Records (ADR)

**Status:** Draft log · **Version:** 0.1 · **Date:** 2026-12-08
Every architecture change must add or update an ADR here and update [PRD.md](PRD.md) and [HLD.md](HLD.md).

---

## ADR-001 — Adopt OpenTelemetry as the ingestion substrate

**Status:** Accepted (2026-12-08)
**Context:** A custom event schema and direct SQLite writes work for a prototype but fork the ecosystem and provide no backpressure, durable buffer or replay.
**Decision:** Emit OTel GenAI semantic conventions; place an OTel Collector at the front door; keep TraceEdge-specific attributes under `traceedge.*`. The custom internal event model is a normalised view, not the wire format.
**Consequences:** Interoperability and free collector processors (redaction, batching, tail sampling); dependency on OTel conventions evolving.

## ADR-002 — Outcome contracts are first-class, versioned artifacts

**Status:** Accepted (2026-12-08)
**Context:** `task_id in env.tasks` cannot express partial effects, cross-system state or contract drift.
**Decision:** Introduce a side-effect-free, resource-budgeted, versioned contract DSL. Contracts are reviewed artifacts, pinned to each evaluation.
**Consequences:** Stronger research contribution and defensible verdicts; authors must write contracts per workflow.

## ADR-003 — Environment is the oracle; LLM judge only parses claims

**Status:** Accepted (2026-12-08)
**Context:** LLM-as-judge evaluates plausibility, not truth, and shares failure modes with the agent.
**Decision:** Ground truth comes from read-only environment probes under a separate identity. LLM/local model may parse the claim only.
**Consequences:** Separates claim from truth — the core differentiator; requires probe access to target environments.

## ADR-004 — Immutable raw events and derived evaluation views

**Status:** Accepted (2026-12-08)
**Context:** Inline evaluation results cannot be re-evaluated when evaluators improve.
**Decision:** Append-only, content-addressed raw events (WORM); evaluations are versioned derived views with `contract_version`, `evaluator_version`, `model_version`.
**Consequences:** Reprocessing and chain of custody; extra storage and a reprocessing pipeline.

## ADR-005 — Cassette and counterfactual replay, not live re-run

**Status:** Accepted (2026-12-08)
**Context:** LLM non-determinism makes "re-run the agent" irreproducible.
**Decision:** Record cassettes (tool/LLM outputs, clock, RNG seed) and environment snapshots. Counterfactual replay changes exactly one variable.
**Consequences:** Honest reproducibility and attribution; cassette completeness must be enforced.

## ADR-006 — Verifier identity isolated from agent identity

**Status:** Accepted (2026-12-08)
**Context:** A verifier sharing the agent's credentials does not provide independent evidence.
**Decision:** Separate read-only identity, short-lived credentials, separate network policy, explicit trust boundary.
**Consequences:** Credible ground truth and least privilege; more setup for adopters.

## ADR-007 — Dashboard last and read-only

**Status:** Accepted (2026-12-08)
**Context:** The dashboard is the least defensible component and consumes time without strengthening the thesis.
**Decision:** Build it in M6, read-only, investigation-oriented.
**Consequences:** Research and SDK mature first; demo polish arrives late.

---

## ADR-008 — Incidents are automatically compiled into regression cases

**Status:** Accepted (2026-12-08) (CR-005)
**Context:** Eval suites are usually written by hand after an incident, so the same failure can recur across releases.
**Decision:** Add an Incident-to-Regression Compiler that converts a verified verdict + trace + cassette into a deterministic regression case with a versioned contract and generated pytest stub.
**Alternatives considered:** Manual eval authoring; replay-only debugging; no regression automation.
**Consequences:** Closed assurance loop and a measurable "regression conversion rate"; compiled cases must stay version-pinned.

## ADR-009 — Release decisions are signed Assurance Certificates, not scores

**Status:** Accepted (2026-12-08) (CR-005)
**Context:** A dashboard score does not survive audit or dispute, and can be changed without evidence.
**Decision:** Emit a canonical JSON certificate containing agent version, contract versions, metrics, evidence hashes and an HMAC signature; CI gate fails on unsupported claims or missing regressions.
**Alternatives considered:** Plain JSON report; external scoring service; manual sign-off.
**Consequences:** Tamper-evident, portable release artifact; key management becomes a new operational responsibility.

---

## ADR-010 — External benchmarks via normalized adapter; local models parse claims only

**Status:** Accepted (2026-12-08)
**Context:** Public agent benchmarks (τ-bench, BFCL, AgentDojo, AgentBench, xLAM, ToolMind, grounded-ai/agent-decision-eval) provide ground-truth state and licensed datasets. Copying them into the product is a license and scope risk; ignoring them weakens external validity.
**Decision:** Ingest benchmark records through a normalized JSONL adapter (`benchmark/external_adapter.py`), compile `goal_state` into TraceEdge contracts, and compare verdicts with benchmark labels. Local Ollama models may parse claims; they never determine truth. Fine-tuning a small model is a post-stabilization roadmap item, not current scope.
**Alternatives considered:** Hard-code a single benchmark; use an LLM judge for truth; start fine-tuning now.
**Consequences:** License-aware external validity and reproducible comparison; dataset licensing review and held-out evaluation required before any future training.

---

## ADR template for new decisions

```markdown
## ADR-### — Short title
**Status:** Accepted (2026-12-08) | Accepted | Superseded by ADR-###
**Context:** What forces the decision.
**Decision:** What we will do.
**Alternatives considered:** Brief list.
**Consequences:** Benefits and costs.
**Affected PRD items:** FR/NFR IDs.
```
