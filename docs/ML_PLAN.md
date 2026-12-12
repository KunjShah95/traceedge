# TraceEdge Model Lab Plan

**Status:** plan · **Owner:** Kunj · **Updated:** 2026-12-12
**Progress:** ML1.0 inventory, ML1.1 manifest, ML1.2 splits, ML1.3 dataset card and ML1.5 dataset export done; ML1.4 audit labelled (trace-level P 1.00 / R 0.94, fresh sample; single-rater, spot-check pending). ML2 harness done for `claim_detection` (baseline + local + OpenAI-compatible adapters, leaderboard JSON); other tasks need labels or trace content. ML3 prep: human labels back-ported into the corpus sample; SFT export deduplicated to 171 unique inputs (120 train / 25 dev / 26 test, zero cross-split duplicates, trusted origins only — see `quality` in `datasets/traceedge-ml/manifest.json`); training runs done: CPU smoke on the 171-example human/curated SFT (test 1.0, n=26) and a GPU run on the 1,280-row balanced AI-rated set (test 0.9841, n=189, vs lexical 0.9259 and zero-shot 0.5873; human-test cross-eval 0.9615, n=26 — `benchmark/results/ml3_balanced_claim_detector.json`). Batch-2 AI marking complete (1,500 rows, 973 true); balanced 60/40 export at `datasets/traceedge-ml/sft/claim_detection_balanced_ai.jsonl`. Tiny-n caveats apply throughout; see ML3 results below.
**Parent:** [ROADMAP §6](ROADMAP.md#6-model-lab-own-framework-datasets-benchmarks-fine-tunes)

The goal is a self-owned loop: traces → versioned datasets → benchmarks of current models → small fine-tuned models → assurance gate. This document is the executable plan for that loop. Each phase is a shippable artifact with an exit check, not a prose milestone.

---

## 0. What we already own

| Asset | Where | Why it matters for the model lab |
|---|---|---|
| Evidence-linked trace schema | `src/traceedge/grounding/model.py` | The unit of every dataset row |
| Loaders for published runs | `src/traceedge/grounding/datasets.py` | τ-bench, τ²-bench, AgentDojo already normalised |
| Environment-derived labels | benchmark result files | Labels come from the world, not from model self-report |
| 29,477 real runs, 5,380 replayed | `benchmark/results/real_runs.json` | The real-data core of the corpus |
| Outcome contracts | `benchmark/tau2_contracts.py`, `benchmark/agentdojo_contracts.py` | Field-level failure labels |
| Guard replay | `benchmark/results/guard_replay.json` | Prevention labels (block / confirm / allow) |
| Local model runner | `benchmark/local_models.py` | Ollama baselines, no API cost |
| Scale services | `deploy/` | OTel Collector, Redpanda, ClickHouse, PostgreSQL, SeaweedFS |
| CI | GitHub Actions, Python 3.11–3.13 | Every phase must stay green |

What we do **not** own yet: a dataset manifest, a split protocol, a model-agnostic benchmark harness, a training pipeline, a model registry.

---

## 1. Operating principles

1. **One phase, one artifact, one exit check.** A phase is done when its check runs from a clean checkout, not when the code is written.
2. **Ground truth is environment evidence or human labels.** Model output, teacher labels and synthetic labels are never ground truth; they are inputs with a provenance tag.
3. **Split by task × fault × model, never by row.** No task may appear in both train and test.
4. **Every number is reproducible:** seed, commit, dataset hash, tokenizer, hyperparameters, model version.
5. **Synthetic for coverage, real for calibration.** Report them separately and never pool them.
6. **No silent regressions.** A new model or dataset version ships only if the assurance gate passes.

---

## 2. Swarm execution model

A full swarm is the wrong default for this repo. Use a **lead + specialists** shape:

| Role | Count | Responsibility | Can write? |
|---|---|---|---|
| Lead | 1 | Owns the phase plan, resolves conflicts, merges, runs the exit check | Yes, all files |
| Scout | 0–3 | Read-only inventory: data files, loaders, services, model APIs | No |
| Builder | 0–2 | One artifact each, in disjoint paths | Only its own paths |
| Verifier | 0–1 | Runs tests/benchmarks on the merged result, reports failures | No |
| Scribe | 0–1 | Dataset card, model card, reproducibility manifest | Only docs it owns |

Rules:

- Fan out only at the start of a phase, for inventory and disjoint builds.
- Maximum 3 concurrent subagents; more adds merge cost, not speed.
- Every subagent returns a **file manifest** (paths touched) plus commands run.
- No two writers share a file. The lead merges and is the only one who commits.
- A phase does not fan out again until its exit check is green.
- Subagents get the phase brief, not the whole conversation; the plan file is the shared context.

---

## 3. Phase ML1 — Dataset and corpus

**Exit check:** `python -m benchmark.dataset_manifest --check` passes; dataset card published; zero task overlap between splits.

### ML1.0 Inventory (Scout, read-only)

- Enumerate every data source: `benchmark/data/`, `benchmark/results/`, loader outputs, contract files, audit sample.
- For each: rows, fields, licence, upstream URL/commit, label definition, provenance.
- Output: `benchmark/results/dataset_inventory.json`.

### ML1.1 Manifest (Builder)

- `benchmark/dataset_manifest.py`: hash every corpus file, count rows per source × model × domain × fault, record schema version.
- Deterministic JSON output; `--check` verifies hashes against the committed manifest.
- Output: `benchmark/results/dataset_manifest.json`.

### ML1.2 Split protocol (Builder)

- Group key: `task_id` (fall back to a stable hash of trace fields).
- Assign groups to `train / dev / test` with a fixed seed, stratified by source and fault class.
- Assert: no group crosses splits; every split covers every fault class present in the corpus.
- Output: `benchmark/results/splits.json`.

### ML1.3 Dataset card (Scribe)

- `docs/DATASET_CARD.md`: motivation, sources and licences, collection process, label definitions, counts, splits, known biases, limitations, redaction, intended use, maintenance.
- Follow the Datasheets for Datasets / dataset-card conventions.

### ML1.4 Label audit (Verifier + human)

- Human-label the 150-row sample (`benchmark/results/real_runs_audit_sample.jsonl`).
- Report detector precision/recall with CIs; record agreement per label class.
- Output: `benchmark/results/label_audit.json`.

### ML1.5 Dataset export (Builder)

- `datasets/build_dataset.py` joins the corpus with the split assignments and writes `datasets/traceedge-ml/records.jsonl`, `sft/claim_detection.jsonl` and `manifest.json`.
- Only `environment`, `human` and `curated` labels may become supervised targets; `model` labels stay as features.
- Exit check: `python -m datasets.build_dataset --check`.

**Dependencies:** none external; all data is local. **Blocks:** ML2, ML3.

---

## 4. Phase ML2 — Benchmark the current models

**Exit check:** `python -m benchmark.model_bench --all --check` reproduces the committed leaderboard JSON.

### ML2.1 Task schema (Builder)

- `benchmark/model_bench.py` defines tasks: claim detection, failure attribution, contract inference, guard decision, effect classification.
- Each task: input view, allowed context, label, metric, split.
- Tasks read only from ML1 splits.

### ML2.2 Model adapters (Builder)

| Adapter | Models | Notes |
|---|---|---|
| `local` | Ollama (`qwen2.5:0.5b`, 3b, 7b; embed models) | No API cost, offline |
| `openai` | GPT-4o/4.1 family | Key from env; never committed |
| `anthropic` | Claude family | Key from env |
| `gemini` | Gemini family | Key from env |
| `openrouter` | Any routed model | One interface, many models |
| `traceedge` | Our own baselines (lexical, rule-based) | The floor every model must beat |

- Adapter contract: `predict(task, example) -> StructuredOutput`; no model sees the label.
- Retries, rate limits, caching by content hash, and a hard cost ceiling per run.

### ML2.3 Metrics (Builder)

- Detection: precision, recall, F1, AUROC with bootstrap CIs.
- Attribution: exact-span match, primary-field accuracy.
- Guard: stop rate vs benign-interruption rate at fixed operating points.
- Cost/latency: tokens, USD, p50/p95 latency.
- Calibration: reliability bins and ECE.

### ML2.4 Leaderboard (Scribe)

- `benchmark/results/model_bench.json` + `docs/LEADERBOARD.md` section.
- One command regenerates every row; every row carries commit, date and dataset hash.

**Dependencies:** ML1 splits; API keys for hosted models; Ollama for local. **Blocks:** ML3.

---

## 5. Phase ML3 — Fine-tune small models

**Exit check:** the fine-tuned model beats the lexical baseline and matches a larger judge at lower cost on the held-out test split, with no regression on prior suites.

### ML3.0 Baselines

- Record lexical, rule-based and best hosted-model scores per task from ML2.

### ML3.1 Training mix

- Real human labels (highest weight), real environment labels, contract-derived labels, synthetic coverage data, teacher-distilled labels (provenance tagged).
- Deduplicate against the test split by task and near-duplicate text.
- Output: versioned mix manifest with weights and hashes.

### ML3.2 Training

- Start with a small open base (0.5b–3b) and LoRA/QLoRA; full SFT only if the gap justifies it.
- Fixed recipe: tokenizer, max length, seed, one-batch overfit sanity check, then a small sweep.
- Track loss, eval per task, and cost; checkpoint every run.

### ML3.3 Evaluation gate

- Evaluate on the untouched test split plus adversarial slices (injection, wrong effect, omitted effect).
- Compare against baselines with paired bootstrap CIs.
- Reject on any regression in the guard or attribution slices.

### ML3.4 Model card

- `docs/MODEL_CARD.md`: base model, data mix, intended use, limits, eval table, licence.

### Results so far (2026-12-12)

Balanced AI-rated run (`datasets/build_balanced_sft.py` → `claim_detection_balanced_ai.jsonl`, 1,280 rows at 60/40; LoRA r=8 on Qwen2.5-0.5B-Instruct, 3 epochs, GPU/bf16):

| Split (n) | Lexical | Zero-shot base | LoRA tuned |
|---|---|---|---|
| Dev (190) | 0.72 acc | — | 0.9579 acc |
| Test (189) | 0.9259 acc · F1 0.932 | 0.5873 acc | **0.9841 acc [0.954, 0.995] · F1 0.986** |
| Human test cross-eval (26) | 0.9231 acc | — | 0.9615 acc |

Caveats: the balanced test labels are AI-rater marks (the adapter partly learns the rater's conventions); the human cross-eval is the transfer check and is only n=26. The zero-shot base predicts "true" ~97% of the time — most of the fine-tune gain is unlearning that bias. Results: `benchmark/results/ml3_balanced_claim_detector.json`; reproduce with the command in `datasets/train_claim_detector.py`. A model card (ML3.4) is still owed before any adapter is shipped.

**Dependencies:** ML1 + ML2; GPU or rented compute. **Blocks:** ML4.

---

## 6. Phase ML4 — Flywheel

**Exit check:** one automated cycle (new trace → label → benchmark → retrain decision → gate) runs end to end and refuses a regressing model.

- Trace intake from the deploy stack; redaction before storage.
- Label queue: environment labels automatic, human labels batched.
- Retrain trigger: enough new labels or a benchmark shift.
- Registry: model name, hash, dataset hash, metrics, certificate.
- Gate: `traceedge` assurance certificate must pass before a model is promoted.

**Dependencies:** ML1–ML3, deploy services. **Blocks:** nothing; it is the steady state.

---

## 7. Services and environments

| Need | Service | Phase |
|---|---|---|
| Trace intake, durable log | OTel Collector, Redpanda | ML4 |
| Hot store / analytics | ClickHouse | ML1 counts, ML4 |
| Metadata, splits, registry | PostgreSQL (+ RLS) | ML1.2, ML4 |
| Evidence and checkpoint storage | SeaweedFS / S3 | ML1.1, ML3 |
| Local inference | Ollama | ML2, ML3 |
| Hosted inference | OpenAI, Anthropic, Gemini, OpenRouter | ML2 |
| Compute | local GPU or rented | ML3 |

Everything except hosted APIs and GPU compute is already in `deploy/`.

---

## 8. Risks and non-goals

| Risk | Mitigation |
|---|---|
| Test-set leakage through fine-tuning | Task-level splits; near-duplicate check before training |
| Synthetic data inflates scores | Report synthetic and real separately; synthetic never in the test split |
| Benchmark overfitting | Hold out a private slice; rotate it each release |
| API cost creep | Hard ceiling per run; cache by content hash; local models first |
| GPU unavailability | LoRA on a small base; rent only for the final run |
| Model outputs mistaken for labels | Provenance field on every label; environment/human only in test |

**Non-goals for now:** training a base model from scratch, RLHF, multi-GPU training, serving infrastructure. The lab builds small, specialised, auditable models.

---

## 9. Immediate next actions

1. ML1.0 inventory of local data and loaders. *(scout, read-only)*
2. ML1.1 manifest + `--check`. *(builder)*
3. ML1.2 split protocol with overlap assertions. *(builder)*
4. ML1.3 dataset card. *(scribe)*
5. ML1.4 human label audit of the 150-row sample. *(human + verifier)*

Then ML2.1 task schema and the local adapter, so the harness works end to end before any hosted API is called.
