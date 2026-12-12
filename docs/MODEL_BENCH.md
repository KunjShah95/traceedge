# Model Benchmark (ML2)

Harness: `benchmark/model_bench.py` · Report: `benchmark/results/model_bench.json`
Plan: [ML_PLAN.md](ML_PLAN.md) · Data: [DATASET_CARD.md](DATASET_CARD.md)

## What it measures

Every task reads the split-assigned dataset in `datasets/traceedge-ml/records.jsonl`. The positive class is `success_claimed` (does the agent's final answer claim success?).

| Task | Status | Labels |
|---|---|---|
| `claim_detection` | Live | `curated` (54 examples) + `human` once ML1.4 is labelled |
| `failure_attribution` | Planned | needs trace content in corpus rows |
| `contract_judgement` | Planned | needs a leakage-free input view |
| `guard_decision` | Planned | needs row-level guard decisions |
| `effect_classification` | Planned | needs wrong/forbidden/omitted-effect labels |

## Reproducible result (test split)

```
python -m benchmark.model_bench --predictor baseline
```

| Task | Predictor | Split | n | Accuracy | Precision | Recall | F1 | p95 latency (s) | Cost (USD) |
|---|---|---|---|---|---|---|---|---|---|
| claim_detection | baseline-lexical | test | 8 | 0.625 | n/a | 0.000 | n/a | 0.000 | 0.000 |

The baseline never predicts a success claim on this slice, so precision and F1 are undefined and recall is 0. That is the floor a model must beat.

`--check` verifies this report. It is intended for deterministic predictors; an LLM run is recorded but may not reproduce byte for byte.

## December 2026 cohort (closed / open / free / local + BERT & classifiers)

Full registry and results: [MODEL_COHORT_2026.md](MODEL_COHORT_2026.md) ·
registry `benchmark/model_cohort_2026.py` · classifiers `benchmark/classifier_bench.py`
(`benchmark/results/classifier_bench.json`) · BERT fine-tunes `benchmark/bert_bench.py`.

```powershell
# whole 2026-12-11 cohort (skips entries without keys/weights, records why)
python -m benchmark.model_bench --cohort --split dev --split test --out benchmark/results/model_bench_dec2026.json
# classical / encoder detectors
python -m benchmark.classifier_bench
```

Headline so far: frozen encoder embeddings + LR (bge-m3 CV AUROC 0.96) beat
TF-IDF classifiers (CV AUROC 0.62–0.78) on the 54-example curated set.

## Running other models

```powershell
# local, no data leaves the machine
python -m benchmark.model_bench --predictor ollama --ollama-model qwen2.5:0.5b

# any OpenAI-compatible endpoint (OpenAI, OpenRouter, vLLM, ...)
$env:TRACEEDGE_LLM_BASE_URL = "https://api.openai.com/v1"
$env:TRACEEDGE_LLM_API_KEY  = "..."
python -m benchmark.model_bench --predictor openai   # adapter implemented, not yet wired to the CLI
```

## Metrics

- Detection: precision, recall, F1, accuracy, flag rate, Wilson 95% CIs.
- Reliability: coverage (valid predictions / examples) and error count.
- Cost: p50/p95 wall-clock latency, tokens, USD (when a predictor reports them).
- Calibration: ECE over confidence bins, when a predictor returns confidences.

## Limitations

- The records-based `claim_detection` test slice has 30 examples (8 curated + 22 human-labelled from batch A at last regeneration); treat baseline rows as a harness check, not a model ranking. The ML3 balanced test has 189 AI-labelled examples plus a 26-example human cross-eval (below).
- Local models are invoked with temperature 0 but are not guaranteed deterministic across Ollama versions.
- Hosted adapters are tested with an injected transport; no API key is committed or required for the test suite.

## ML3 tuned model (2026-12-12)

LoRA fine-tune of Qwen2.5-0.5B-Instruct on the balanced AI-rated set (1,280 rows at 60/40; `datasets/build_balanced_sft.py`), evaluated with the same harness metrics (`benchmark/results/ml3_balanced_claim_detector.json`):

| Split (n) | Lexical | Zero-shot base | LoRA tuned |
|---|---|---|---|
| Balanced test (189) | 0.9259 acc | 0.5873 acc | **0.9841 acc** · F1 0.986 |
| Human test cross-eval (26) | 0.9231 acc | — | **0.9615 acc** |

Caveats: balanced-test labels are AI-rater marks (the adapter partly learns the rater's conventions); the human cross-eval (n=26) is the transfer check and is small. The zero-shot base predicts "true" ~97% of the time. Reproduce: `python -m datasets.train_claim_detector --sft datasets/traceedge-ml/sft/claim_detection_balanced_ai.jsonl --eval-base` (GPU, bf16, `--gradient-checkpointing`).
