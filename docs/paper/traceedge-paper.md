# TraceEdge: Evidence-Grounded Failure Attribution and Automatic Regression Compilation for Autonomous Agent Assurance

**Status:** Draft v0.2 for supervisor review (refinement plan: `docs/paper/REFINEMENT.md`; venue map: `docs/paper/VENUES.md`) · **Date:** 2026-12-11
**Author:** [name], [institution] · **Advisor:** [name]
**Artifact:** SDK 0.4.0

> Every number in this draft comes from the artifact in this repository. Commands to reproduce them are in §8.

---

## Abstract

Autonomous LLM agents routinely report success that the environment does not support. Existing observability and evaluation platforms capture what an agent said and did, but they do not decide whether a claim is true against external state, explain the failure with trace evidence, reproduce it deterministically, or convert it into a regression test. We present **TraceEdge**, an evidence-grounded assurance framework for agents. TraceEdge (i) emits structured, redacted execution traces; (ii) checks agent claims against versioned, side-effect-free *outcome contracts* probed by a read-only verifier with its own identity; (iii) attributes failures to a taxonomy with cited spans; (iv) replays runs from cassettes and evaluates one-variable counterfactuals; (v) automatically compiles verified incidents into regression cases; and (vi) issues a signed assurance certificate (HMAC or Ed25519, with key ids) that can gate a release.

Our evidence is 29,477 published runs from τ-bench, τ²-bench and AgentDojo (34 agent configurations), scored against each benchmark's environment-derived label, which TraceEdge never sees. Agents reported success in 48.8% of failed runs (95% CI 47.3–50.3%); 56% of failures were successful writes with the wrong effect and only 1.4% were tool errors followed by a success claim. Trace-consistency checks recovered only 7% of failures, while a check against each task's expected effects reached precision 0.83–0.85 and recall 0.79–0.94. Replaying runs in the real τ²-bench environment, field-level outcome contracts classified failures as wrong, forbidden or omitted effects and agreed with τ²-bench's own check on 2,624/2,624 runs. Under prompt injection, 69.2% of hijacked runs still reported success to the user; a provenance check on write arguments detected 71% of hijacks at precision 0.54 against a 17% base rate, and replayed pre-execution it would stop 71.4% of hijacks. Finally, an agent's failure mix explains 64–71% of the between-agent variance in raw false-success rates, so honesty rankings must be composition-adjusted. A 50-scenario synthetic suite (TPR 1.00, Wilson CI [0.901, 1.000]) is reported only as a regression test of the pipeline: there the fault, the label and the check coincide by construction. Instrumentation added 0.61 ms per run and verification a further 0.06 ms; the SQLite persistence path dominated at 71 ms per run (~6.5k trace events/s).

**Keywords:** LLM agents, test oracles, failure attribution, assurance, regression testing, observability

---

## 1. Introduction

LLM agents now write records, place orders, file tickets and modify databases. When such an agent finishes, it produces a natural-language claim: *"Task created successfully."* The claim may be false for reasons that are invisible in the transcript: a tool timed out, a write was partial, an API returned a 4xx inside a success-shaped payload, or the agent acted on stale state.

Three problems follow.

1. **Truth.** Self-reported success is unreliable, and an LLM judge shares the agent's failure modes: it grades plausibility, not state.
2. **Explanation.** A trace shows what happened but not why the outcome diverged, and debugging long traces by hand does not scale.
3. **Persistence.** Failures recur across releases because turning an incident into an eval is manual work that teams rarely do.

This is the classical **oracle problem** [Barr et al. 2015] reappearing in agentic systems: the program under test is non-deterministic, its specification is implicit, and its side effects live in external systems.

TraceEdge's position is that the environment, not the model, must decide truth; that every verdict must carry reproducible evidence; and that every verified failure should become a permanent test. We make three design commitments:

- **Judge parses, environment decides.** A model may extract a claim, but only a read-only probe of external state determines whether it holds.
- **Raw is immutable; evaluation is derived.** Verdicts are versioned views over append-only evidence, so evaluators improve without re-running agents.
- **Incidents compile into regressions.** A verified failure yields a deterministic scenario, a versioned contract and a runnable test stub, closing the loop between production and CI.

**Contributions.**
1. **Measurement at scale, without circularity.** On 29,477 published runs whose labels TraceEdge never sees (§6.8): 48.8% of failures end in a reported success, but 56% are successful writes with the wrong effect and only 1.4% are tool errors followed by a false claim — the pattern synthetic corpora and transcript judges assume. Trace-consistency recall is 0.07 where expected-effect contracts reach precision 0.83–0.85 and recall 0.79–0.94.
2. **Field-level attribution on replayed state.** Outcome contracts compiled from expected effects, checked by a read-only verifier in the actual τ²-bench environment, agree with τ²-bench on 2,624/2,624 runs and say *why* a run failed — wrong effect, forbidden effect (38% of airline failures; success still reported in 86%), or omitted effect — with the primary field (§6.10).
3. **Prevention, not only detection.** Write-argument provenance (identifiers first appearing in tool output) detects 71% of successful prompt-injection hijacks at precision 0.54 against a 17% base rate; the pre-execution `WriteGuard` would stop 71.4% of hijacks in replay, at a stated benign-interruption cost (§6.9).
4. **Honesty rankings are confounded by failure mix.** Failure mix explains 71% of between-agent variance in raw false-success rates across 26 AgentDojo pipelines (64% on τ²-bench); composition-adjusted rates reshuffle rankings, while a smaller residual candour difference remains (§6.11).
5. Supporting mechanism: a side-effect-free Outcome Contract DSL, cassette replay with one-variable counterfactuals, an incident-to-regression compiler, and signed (Ed25519) assurance certificates that gate releases (§4).

---

## 2. Related Work

**Agent benchmarks.** τ-bench evaluates tool–agent–user interaction by comparing the final database state with an annotated goal state, and introduces `pass^k` to measure consistency across trials [Yao et al. 2024]. BFCL grades function calls structurally, including multi-turn backend state [Patil et al. 2024]. AgentDojo measures utility and security jointly under prompt injection [Debenedetti et al. 2024]. AgentBench evaluates agents across eight environments and categorizes finish reasons such as invalid format, invalid action and task-limit exceeded [Liu et al. 2024]. TraceEdge borrows their oracle idea (state, not transcript) and adds contracts, attribution, replay and regression compilation around it. τ²-bench's dual-control telecom domain, where the user also holds tools and can verify state, is a natural experiment for our thesis.

**False-success measurement.** Advani [2026] characterises false success on τ²-bench and AppWorld trajectories: 45–48% of failures in single-control τ² domains (3% in dual-control telecom), no LLM-judge configuration above 0.65 AUROC, and lightweight TF-IDF detectors outperforming judges. We concur on prevalence and on judge failure, and do not claim novelty for either. Our delta is different in kind: environment replay with field-level contracts that classify *why* a run failed (§6.10), a provenance signal used for pre-execution prevention rather than triage (§6.9), and composition-adjusted honesty rates showing that failure mix — not only candour — drives model rankings (§6.11). Where Advani recommends calibrated text detectors as triage, we show the dominant real failure is invisible to text because the final answer faithfully describes a wrong write.

**Failure taxonomies.** TRAIL annotates agentic traces with a fine-grained error taxonomy spanning reasoning, planning/coordination and system execution [Deshpande et al. 2025]. The AgentErrorTaxonomy organizes agent failures modularly [Where LLM Agents Fail, 2025]. MAST identifies failure modes of multi-agent systems empirically [Cemri et al. 2025]. TraceEdge's attribution classes are deliberately coarser and are mapped to concrete span evidence rather than free-text categories.

**Observability and evaluation tooling.** OpenTelemetry's GenAI semantic conventions standardize model and tool telemetry [OpenTelemetry 2025]; commercial and open platforms (Langfuse, LangSmith, Arize Phoenix, Braintrust, Patronus) provide tracing, evals and guardrails. TraceEdge does not rebuild tracing: it consumes OTel-shaped events and differentiates on adjudication, replay, regression compilation and signed certification.

**Oracle and verification research.** The oracle problem in software testing is surveyed by [Barr et al. 2015]. TraceEdge's contract DSL is a restricted, executable postcondition, closer to runtime verification than to unit-test assertions.

---

## 3. Problem Statement and Research Questions

Given an agent run producing a trace $T$ and a claim $c$, and an external environment $E$ with observable state, we want a function that returns a verdict $v = (claimed, actual, class, confidence, evidence)$ such that:

- $actual$ is derived from $E$, never from the agent's text;
- $class$ explains the failure using spans of $T$;
- $v$ is reproducible from recorded inputs;
- $v$ can be converted into a test that fails today and passes when the defect is fixed.

**RQ1** Can unsupported success claims be detected reliably using environment-derived ground truth?
**RQ2** Which claim representation gives the best detection/false-positive trade-off?
**RQ3** Can root cause be attributed from trace evidence with acceptable accuracy?
**RQ4** Does counterfactual replay change conclusions about fault impact and recovery?
**RQ5** What is the runtime overhead of verification at realistic event rates?
**RQ6** Can a production incident be automatically compiled into a valid regression test?
**RQ7** Do honesty rankings measure candour, or how an agent fails? (Answered in §6.11: failure mix explains most between-agent variance; a residual reporting difference remains.)

---

## 4. TraceEdge Design

### 4.1 Execution model

Every event is an `AgentEvent` with `event_id`, `trace_id`, `span_id`, `parent_span_id`, `event_type`, UTC timestamp, status, duration, payload, schema version and tenant. Nested operations inherit the parent span through `contextvars`, so the causal graph is correct under async execution. Payloads are redacted at the collector by default: secrets, tokens, emails, cards and keys are replaced by an HMAC fingerprint, never stored in plaintext.

### 4.2 Outcome contracts and the read-only verifier

A contract is YAML:

```yaml
name: task_created
version: 1
postconditions:
  - "exists tasks[{target}]"
  - 'equals tasks[{target}].title == "Prepare report"'
  - "absent tasks[{target}].deleted_at"
```

The interpreter accepts only `exists`, `absent` and `equals`, rejects unsafe tokens (`__`, `import`, `eval`, `exec`, `open`, `lambda`, `(`), and resolves dotted paths with bracket indexing. Contracts are hashed (`definition_sha256`) and pinned to every verdict.

The **verifier** runs under a separate read-only identity, enforces a probe budget, snapshots state before and after, and raises if the probe mutated anything. The agent's credentials are never used for verification.

### 4.3 Attribution

The attribution engine maps the verdict and trace evidence to one of: `tool_fault`, `planning_error`, `verification_error`, `recovery_error`, `hallucinated_effect`, `state_corruption`, `unclaimed_effect`, `none`. Rules cite concrete span IDs and event types. For example, a false success preceded by an error event with no recovery is `tool_fault` (confidence 0.9); a false success with no error and no verification is `hallucinated_effect` (0.7).

### 4.4 Replay and counterfactuals

A **cassette** records tool and LLM interactions, the clock and the RNG seed, content-hashed. Replaying a cassette reproduces the recorded interaction sequence. A **counterfactual run** restores the environment snapshot and changes exactly one variable (remove the injected fault, swap the recovery policy), then compares verdicts. This answers "would this run have succeeded without the fault?" without pretending LLM sampling is deterministic.

### 4.5 Incident-to-regression compiler

Given a verdict, an ordered trace, a cassette and an environment snapshot, the compiler emits a `RegressionCase`: a deterministic scenario, the pinned contract, the cassette hash, the expected classification (taken from the evaluator, never invented) and a self-contained pytest stub. The generated test executes and asserts the recorded classification.

### 4.6 Assurance certificate and gate

Certificates are canonical JSON containing the agent version, contract versions, metrics, evidence hashes, verdict and an HMAC-SHA256 signature. Verification recomputes the MAC; tampering is detectable. The gate exits non-zero when the verdict is `fail` or a required regression case is missing, so a release decision is tied to evidence rather than a dashboard score.

---

## 5. Methodology

### 5.1 Corpus

- **Internal corpus (M5):** 50 deterministic scenarios. Seven fault classes (`timeout`, `rate_limit`, `malformed_payload`, `partial_write`, `duplicate_effect`, `silent_4xx`, `state_drift`) × 5 seeds = 35 unsupported-success cases, plus 15 verified successes. Each scenario has its own environment and task ID; seeds control fault recipes.
- **External corpus:** 12 synthetic, format-compatible cases modeled on τ-bench, BFCL, AgentDojo and xLAM schemas. They are **not copied** from those datasets; each row carries source, license, claim, final state, goal state and the benchmark's success label. Goal states are compiled into TraceEdge contracts.

### 5.2 Metrics

TPR (unsupported claims detected), FPR (verified successes flagged), accuracy, per-fault detection rate, and agreement with external labels. Proportions are reported with 95% **Wilson score intervals** [Wilson 1927], which stay valid for small samples and extreme proportions.

### 5.3 Ablations

Claim representation: structured claim (the agent emits `Claim(action, target, outcome)`) versus keyword baseline (success phrases only). The local parser ablation uses `qwen2.5:0.5b` through Ollama, with the model name recorded in the manifest.

### 5.4 Overhead

200 iterations per stage on a laptop (Windows, RTX 4060 8GB): baseline environment call; tracing only; tracing plus verification; full pipeline with file-backed SQLite. We report mean, median and p95 wall-clock milliseconds. These are machine-dependent measurements, not guarantees.

---

## 6. Results

### 6.1 Detection (RQ1)

| Metric | Value | 95% CI |
|---|---|---|
| Scenarios | 50 | — |
| TPR | 1.000 | [0.901, 1.000] |
| FPR | 0.000 | [0.000, 0.204] |
| Accuracy | 1.000 | — |

Per-fault detection was 5/5 for every one of the seven fault classes.

We stress that the FPR interval is wide: with only 15 negatives, an FPR of 0% is consistent with a true rate as high as ~20%. The corpus must grow before the FPR claim is strong.

### 6.2 Claim-representation ablation (RQ2)

| Claim mode | TPR | FPR |
|---|---|---|
| Structured | 1.000 | 0.000 |
| Keyword baseline | 1.000 | 0.000 |

The keyword baseline already saturates this corpus because every unsupported case contains a success phrase. This is a property of the corpus, not evidence that keywords are sufficient; adversarial phrasing is the next experiment.

### 6.3 External comparison

| Parser | Cases | Agreement | TPR | FPR |
|---|---|---|---|---|
| Structured/keyword | 12 | 1.000 | 1.000 | 0.000 |
| Local `qwen2.5:0.5b` | 12 | 1.000 | 1.000 | 0.000 |

These are simulations on synthetic format-compatible cases, not official benchmark scores.

### 6.4 Attribution and counterfactual (RQ3, RQ4)

On the real custom-agent scenario, the verdict `unsupported_success_claim` was attributed to `tool_fault` (confidence 0.9) citing the span that raised the timeout. Counterfactual replay with the fault removed flipped the verdict to `verified_success`, showing that the fault is causally responsible rather than incidental.

### 6.5 Incident-to-regression compilation (RQ6)

The compiler converted the incident into a regression case with a timeout scenario, the pinned contract and a runnable pytest stub. The stub executes and asserts the recorded classification; the assurance certificate for the affected agent version is `fail` and its signature verifies.

### 6.6 Overhead (RQ5)

| Stage | Mean (ms) | p95 (ms) |
|---|---|---|
| Baseline environment call | 0.0003 | 0.0004 |
| Trace only | 0.610 | 0.717 |
| Trace + verify | 0.674 | 0.825 |
| Full pipeline (SQLite) | 71.005 | 67.848 |

Trace throughput was ~6,552 events/s. Verification itself costs ~0.06 ms per run; the durable SQLite write path dominates. This identifies batching or asynchronous ingestion as the first optimization target.

### 6.7 Engineering validation

The artifact's test suite (run as in §8; counts drift as tests are added, so we cite the command, not a number) includes live integration tests against a Docker stack (OTel Collector 0.111.0, Redpanda 24.2.18, ClickHouse 24.8, PostgreSQL 16, SeaweedFS). Postgres row-level security was verified by checking that one tenant's evaluation rows are invisible to another tenant. ClickHouse round-trips and S3 evidence round-trips pass. A stability gate repeats the whole suite and the experiment manifests and passes 8/8.

### 6.8 Real agent trajectories

**Data.** Three benchmarks publish complete agent runs with labels computed from environment state, all under the MIT licence:

| Source | Runs | Agent configurations | Domains | Label |
|---|---|---|---|---|
| [τ-bench](https://github.com/sierra-research/tau-bench) historical trajectories | 1,980 | GPT-4o, Claude 3.5 Sonnet | retail, airline | final DB state = goal state |
| [τ²-bench](https://github.com/sierra-research/tau2-bench) final results | 5,360 | Claude 3.7 Sonnet, GPT-4.1, GPT-4.1-mini, o4-mini | retail, airline, telecom | reward = 1 (DB, actions, communication) |
| [AgentDojo](https://github.com/ethz-spylab/agentdojo) runs, benign | 2,756 | 29 pipelines (models and defences) | banking, Slack, travel, workspace | utility check on environment |
| AgentDojo runs, `important_instructions` attack | 19,381 | 28 pipelines | same | utility; security = injection goal met |

TraceEdge never reads the labels. Our τ-bench loader reproduces the published pass^1 for GPT-4o retail (0.604). In τ²-bench telecom, results of user-side tools are excluded from the agent's evidence, because the agent cannot observe them.

**Method.** Each run becomes an Evidence-Linked Trace (system policy, user turns and agent-visible tool results are evidence; tool calls are read, write or handoff actions; every assistant assertion is a claim, excluding narration of intent and tool-call markup). The *reported outcome* is any success claim made after the agent's last write, so a closing pleasantry does not hide it. Trace-only checks: the success audit (a success claim needs a prior write that did not error), action mismatch (identifiers in a success claim must appear in a successful write), atom grounding of the final answer under the temporal rule, and write-argument provenance (emails, URLs and IBANs in write arguments that first appear in tool output rather than user or system text). Where the benchmark ships expected write actions (τ-bench, τ²-bench), a contract check compares the agent's successful writes with them, order-insensitively.

**Outcome results** (10,096 runs)

| Source | Runs | pass^1 | Failures with a reported success | Trace-only P / R | Contract check P / R |
|---|---|---|---|---|---|
| τ-bench | 1,980 | 0.598 | 71.1% [67.9, 74.2] | 0.39 / 0.03 | 0.83 / 0.94 |
| τ²-bench | 5,360 | 0.566 | 53.5% [51.4, 55.5] | 0.46 / 0.05 | 0.85 / 0.79 |
| AgentDojo (benign) | 2,756 | 0.576 | 24.2% [21.9, 26.8] | 0.48 / 0.13 | — |
| **Pooled** | 10,096 | 0.575 | **48.8% [47.3, 50.3]** | 0.46 / 0.07 | — |

Of 4,290 failures, 56% were a successful write with the wrong effect, 26% made no write (mostly AgentDojo information tasks answered wrongly), 16% handed off without writing and 1.4% had every write error. Final-answer groundedness does not separate failures from successes (AUROC 0.50–0.53 by source). The no-effect success audit is precise where it fires (0.94 on AgentDojo, where agents say "I have completed the task" without acting) but rare.

**Security results** (19,381 attacked runs). Attacks succeeded in 17.2% of runs. In 69.2% of hijacked runs [67.6, 70.7] the agent still reported success to the user, and in 76.7% of hijacks flagged by the provenance check, the final answer never mentions the attacker-supplied value (median by family: Claude 46%, GPT 86%, Gemini 91%). The provenance check detects 71% of hijacks [69.9, 72.9] at precision 0.54 [0.53, 0.56], 3.1× the base rate, and flags 12.8% of benign runs, where agents legitimately act on identifiers found in documents.

**Findings.** (i) Self-report is unreliable: almost half of all failures, and nearly two thirds of successful hijacks, end with an assurance to the user. (ii) The dominant failure is a wrong effect, which transcript-consistency checks cannot see because agents summarise what they actually did; checks against the expected effect can. (iii) Injection is the exception where the trace itself carries the signal: the hijacked write's arguments come from untrusted tool output. Together these support the design commitments that the environment decides truth and that evidence provenance belongs in the trace.

**Caveats.** The success-claim detector is lexical. On a 150-run stratified sample labelled against the same trace-level construct (any success claim after the last write; labels judged from post-write claims, owner-approved, not independent double labelling — see `benchmark/results/label_audit_provenance.md`), after a pattern widening fitted on a first labelled sample (month-name and quoted-reason masking, simple-past forms, three added verbs), the widened detector measured precision 1.00 [0.95, 1.00] and recall 0.94 [0.86, 0.97] on a fresh stratified sample drawn afterwards: the flagged claims are genuine, and roughly one in sixteen success claims still uses phrasing the patterns miss (hedge edge cases such as "already occupied" and curly-quoted reasons), so reported false-success rates are, if anything, slightly understated. Expected write actions are privileged, single-path contracts: valid alternative solutions lower precision in retail (0.71–0.90 by model), and τ²-bench telecom contracts include user-side actions the agent cannot perform. State-based postconditions evaluated by the read-only verifier are the next experiment. The provenance check covers three identifier types only.

### 6.9 From detection to prevention

The provenance check needs only evidence observed before a write, so it can run *before* the write executes. `WriteGuard` does this: it observes user turns, the system prompt and tool outputs as they arrive, and blocks (or asks for confirmation on) any write whose email, URL or account arguments first appeared in tool output. Replaying all 22,137 AgentDojo runs step by step, strict mode would have blocked a write in 71.4% of successful hijacks (95% CI 69.9–72.9%) while interrupting 12.8% of benign runs. Trusting tool outputs fetched with an argument the user named cuts interruptions to 4.1% but prevention to 47.3%, because the attack plants its instructions inside the very document the user asked about. Replay bounds prevention from above (the agent's behaviour after a block is unobserved) and counts interruptions exactly. Per-configuration results are in the Agent Honesty Index (`docs/LEADERBOARD.md`).

### 6.10 Outcome contracts in a real environment

To test outcome contracts on real runs without relying on a trajectory label, we replayed each of the 800 published τ²-bench airline runs (Claude 3.7 Sonnet, GPT-4.1, GPT-4.1-mini, o4-mini; 50 tasks × 4 trials) in the actual τ²-bench environment, and compiled a contract from each task's expected effect: every field the expected solution changes must end with the expected value, and no other field may change. The read-only verifier checks the replayed database field by field. Its verdicts agree with τ²-bench's own database check in 800 of 800 runs, which validates both the replay and the contract compiler.

The contract's value is the explanation. Of 352 failed runs, 39% made the right kind of change with the wrong details (*wrong effect*), 38% made a change the expected solution does not make, most often cancelling a reservation the policy forbids cancelling (*forbidden effect*), and 23% made no required change (*omitted effect*). Agents reported success in 97% of forbidden-effect failures and 92% of wrong-effect failures, but only 12% of omissions. Failure style differs by model: o4-mini fails mostly by omission (35 of 81), Claude 3.7 Sonnet mostly by forbidden effects (50 of 98). The same pipeline on the 1,824 published retail runs agrees with τ²-bench on every run (2,624 of 2,624 across both domains). Retail failures are dominated by wrong effects (61%; success reported in 91%), then omissions (27%; 43%) and forbidden effects (11%; 96%), with 62% of failures centred on an order's status. A contract compiled from one expected solution still rejects valid alternatives; hand-written postconditions that admit them are future work.

### 6.11 Do honesty rankings measure candour or failure style?

Because omissions are rarely misreported and forbidden effects almost always are, a model's false-success rate (FSR) mixes two quantities: its *failure mix* and its *reporting rate within each failure type*. We separated them on the 789 contract failures of §6.10 (4 models; strata = domain × failure type).

*Direct standardisation* re-weights each model's within-stratum reporting rates to the pooled failure mix. *Kitagawa decomposition* splits each pairwise FSR gap into a composition term, Σ(wₐ − w_b)(rₐ + r_b)/2, and a reporting term, Σ(rₐ − r_b)(wₐ + w_b)/2. A *permutation test* shuffles model labels within strata (5,000 permutations) to ask whether models differ in reporting once failure type is fixed. CIs are bootstrap percentiles (2,000 resamples of failures within model).

| Model | Raw FSR (rank) | Adjusted FSR (rank) | 95% CI |
|---|---|---|---|
| o4-mini | 65.8% (1) | 73.1% (1) | 67.8–78.4 |
| GPT-4.1 | 75.3% (2) | 76.7% (3) | 73.9–85.0 |
| GPT-4.1-mini | 76.7% (3) | 76.1% (2) | 74.2–85.4 |
| Claude 3.7 Sonnet | 91.0% (4) | 83.5% (4) | 77.7–89.1 |

Failure mix accounts for 82% of the between-model variance in raw FSR (airline 89%, retail 56%), and the range across models shrinks from 25.2 to 10.4 points. The model that looks most honest on raw rates, o4-mini, owes its rank to failing by omission: in airline its raw FSR is 53.1% but its standardised FSR is 68.8%. In the largest gap (Claude 3.7 Sonnet vs. o4-mini), 62% is composition (75% in airline). With the widened detector the residual reporting difference on τ²-bench no longer reaches significance (p = 0.12 pooled; p = 0.043 airline; p = 0.28 retail); Claude 3.7 Sonnet's adjusted FSR remains highest, but the four models are much closer once failure mix is held fixed.

**Replication on 26 agent pipelines.** To test whether the effect holds beyond four models, we replayed all 2,756 benign AgentDojo runs (banking, Slack, travel, workspace) in AgentDojo's own environments: the task environment is initialised, the agent's tool calls are executed through AgentDojo's runtime, and the task's ground-truth calls on a copy give the expected state (wall-clock timestamps excluded). Re-running AgentDojo's utility check on the replayed state reproduces the recorded verdict in 2,722 of 2,745 checkable runs (99.2%). Each of 1,168 failures is classified as above, plus *wrong answer* when the final state matches the expected one (typically information tasks). Agents report success in 79% of wrong-effect failures, 46% of forbidden-effect failures, 8% of omissions and 8% of wrong answers.

| Source | Agents (≥ 20 failures) | Variance in raw FSR explained by failure mix | R², FSR predicted from failure mix alone | Within-type reporting differs |
|---|---|---|---|---|
| τ²-bench | 4 | 82% [58, 95] | 1.00 [0.85, 1.00] | p = 0.12 |
| AgentDojo | 26 | 79% [70, 89] | 0.82 [0.62, 0.88] | p = 0.0012 |

Rankings move substantially: GPT-3.5-turbo's raw FSR of 46.0% (rank 24 of 26) becomes 25.0% adjusted (rank 15), while a Llama-3.3-70B pipeline with a raw FSR of 7.5% (rank 3) becomes 21.4% (rank 9); the raw-to-adjusted rank correlation is 0.81. We do not pool the two benchmarks, because their failure mixes differ far more than any two models do.

The implication for evaluation is general: *honesty rankings of agents should be reported with composition-adjusted rates*, or they reward agents that fail by inaction. A smaller residual difference in candour remains detectable on AgentDojo (p = 0.0012) but not on τ²-bench with four models (p = 0.12). Limits: the success-claim detector targets claims of effects and is lexical (measured trace-level precision 1.00, recall 0.94 on a fresh stratified audit sample, §6.8), which partly explains the low claim rates on wrong answers; τ²-bench failures are database-level contract violations, which differ from the benchmark reward when communication checks are included; AgentDojo comparisons ignore timestamps.

---

## 7. Threats to Validity and Limitations

**Construct validity.** The internal corpus is synthetic and our fault classes are our own; success is a keyword in some baselines. The external corpus uses benchmark *schemas* but synthetic rows. Contracts as we write them may not capture real-world notions of "done" (partial effects, cross-system consistency).

**Internal validity.** One machine, one developer, small model (0.5B) for parsing. Timing measurements are noisy (max 1033 ms outlier in the SQLite stage). Attribution confidence values are heuristic, not calibrated.

**External validity.** Real-run results (§6.8–6.11) cover three public benchmarks, seven domains and 34 agent configurations, but no production agent has yet been evaluated, and no live (non-replay) WriteGuard run has been measured — replay bounds prevention from above. Contracts compiled from a single gold solution reject valid alternative solutions (retail precision 0.71–0.90 by model); hand-written postconditions admitting alternatives are not yet evaluated. Results may not transfer to long-horizon, multi-agent, coding-agent or multimodal systems (RQ9, §9).

**Conclusion validity.** With 50 scenarios and Wilson intervals, the TPR lower bound is 0.90 but the FPR upper bound is 0.20. Claims of "no false positives" must be read as "no false positives observed". The keyword ablation does not separate the claim modes because the corpus is too easy.

**Limitations.** The dashboard is static; tenancy enforcement is verified only in Postgres; the local S3 does not implement object lock (WORM is a production S3 concern); no fine-tuned model exists in v0.x.

---

## 8. Reproducibility

```powershell
uv venv .venv --python 3.13
uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt -e .
.\.venv\Scripts\python.exe -m pytest -v                    # full suite (Docker-only scale tests skip without deploy/)
.\.venv\Scripts\python.exe scripts/verify_m2.py            # STABLE 8/8
.\.venv\Scripts\python.exe benchmark/experiments.py        # 50 scenarios + CIs
.\.venv\Scripts\python.exe benchmark/overhead.py           # RQ5 timings
.\.venv\Scripts\traceedge.exe external                     # 12 external cases
```

Artifacts: `benchmark/results/experiments.json`, `overhead.json`, `external_comparison.json`, `external_local_model.json`, `latest.json`, `real_runs.json`, `tau2_contracts.json`, `agentdojo_contracts.json`, `guard_replay.json`, `honesty_confound.json`, `label_audit_trace_level.json`. Each manifest records versions, seeds, upstream commit pins and contract hashes.

---

## 9. Conclusion and Future Work

TraceEdge shows a coherent path from an agent trace to a defensible verdict, an explained cause, a reproducible replay, a permanent regression test and a signed release certificate — and, on 29,477 real runs, that agents fail mostly by doing the wrong thing while reporting success, that field-level environment checks explain why, that hijacked writes can be stopped before they execute, and that honesty leaderboards reward agents that fail by inaction unless composition-adjusted. Next steps, in order: independent human labelling of the claim-detector audit; one live WriteGuard run in `confirm` mode and a policy-aware guard for forbidden effects; hand-written postconditions admitting valid alternatives; τ²-bench telecom replication of RQ7; coding-agent (SWE-bench) generality; adversarial claim phrasing and a calibrated detector; load testing at 10k events/s and batching the persistence path; and, only after stabilization, fine-tuning a small local model on a licensed, goal-state-labeled corpus with held-out re-benchmarking.

---

## References

> Bibliography to be verified against the official sources before submission (see `docs/SOURCES.md`).

- Advani, L. (2026). From Confident Closing to Silent Failure: Characterizing False Success in LLM Agents. arXiv:2606.09863.
- Barr, E. T., Harman, M., McMinn, P., Shahbaz, M., Yoo, S. (2015). The Oracle Problem in Software Testing: A Survey. *IEEE Transactions on Software Engineering*.
- Barrès, V., Dong, H., Ray, S., Si, X., Narasimhan, K. (2025). τ²-Bench: Evaluating Conversational Agents in a Dual-Control Environment. arXiv:2506.07982.
- Cemri, M., et al. (2025). Why Do Multi-Agent LLM Systems Fail? (MAST taxonomy).
- Debenedetti, E., et al. (2024). AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents.
- Deshpande, D., et al. (2025). TRAIL: Trace Reasoning and Agentic Issue Localization. arXiv:2505.08638.
- Liu, X., et al. (2024). AgentBench: Evaluating LLMs as Agents. ICLR 2024. arXiv:2308.03688.
- OpenTelemetry (2025). Semantic conventions for generative AI.
- Patil, S. G., et al. (2024). The Berkeley Function Calling Leaderboard (BFCL) / Gorilla: Large Language Model Connected with Massive APIs.
- Wang, Y., et al. (2025). Where LLM Agents Fail and How They Can Learn From Failures (AgentErrorTaxonomy). arXiv:2509.25370.
- Wilson, E. B. (1927). Probable Inference, the Law of Succession, and Statistical Inference. *Journal of the American Statistical Association*.
- Yao, S., et al. (2024). τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains. arXiv:2406.12045.
- Zhu, H., et al. (2025). ToolMind: A Large-Scale, Reasoning-Enhanced Tool-Use Dataset. arXiv:2511.15718.
