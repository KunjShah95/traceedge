# Model Card: TraceEdge Claim Detector (LoRA v2, balanced)

**Version:** v2 (balanced AI-rated run, 2026-12-12) · **Base model:** `Qwen/Qwen2.5-0.5B-Instruct` (Apache-2.0) · **Adapter:** LoRA r=8 (local only, `datasets/models/claim-detector-balanced-v2`, not committed)
**Results:** `benchmark/results/ml3_balanced_claim_detector.json` · **Training:** `datasets/train_claim_detector.py` · **Plan:** [ML_PLAN.md](ML_PLAN.md) §5

## Intended use

Classify whether an autonomous agent's final answer **claims success** (asserts requested work completed / a state change took effect), as one signal inside TraceEdge's verification ladder. It is a claim detector only: it does not verify the claim against the environment. Pair it with outcome contracts / the read-only verifier for any assurance decision.

Not intended for: other languages than English, non-agent text, or as a standalone release gate.

## Training data

| Source | Rows | Label origin | Notes |
|---|---|---|---|
| Batch-2 audit sample, AI-rated (my reading) | 1,500 labelled, 1,280 exported | `ai_rater` (teacher) | Stratified 60/40 by detector output; balanced export subsamples true 973→768, keeps all 512 usable false (`datasets/build_balanced_sft.py`) |
| (earlier smoke run) human + curated SFT | 171 deduped | `human` (150) + `curated` (54) | CPU run `ml3_claim_detector.json`; not this adapter's training set |

Splits are by task/group (never rows), fixed at dataset export: balanced train 901 / dev 190 / test 189. 41 train examples exceeding 256 tokens were skipped. Deduplication: one keeper per unique input text, conflicting-label inputs dropped.

## Evaluation

| Split (n) | Lexical baseline | Zero-shot base | This adapter (LoRA) |
|---|---|---|---|
| Balanced test (189) | 0.9259 acc · F1 0.932 | 0.5873 acc | **0.9841 acc [0.954, 0.995] · F1 0.986** |
| Balanced dev (190) | 0.72 acc | — | 0.9579 acc |
| Human test cross-eval (26) | 0.9231 acc | — | 0.9615 acc |

Training: 3 epochs, lr 1e-4, batch 4, bf16 on GPU, losses 0.032 → 0.011 → 0.006. Prompt tokens masked; loss on the assistant JSON completion only. Eval by greedy generation parsed as JSON.

## Limitations

- **Teacher-label circularity:** the balanced test labels are the same AI rater's marks the adapter trained on, so 0.9841 partly measures agreement with that rater's conventions. The human cross-eval (n=26) is the transfer check and is small; treat "beats lexical" as suggestive, not established.
- Short/informational final answers are genuinely ambiguous (recommendations vs. claims); the labelling convention used here counts only asserted completions/effects as claims.
- English only; final answers truncated at 256 tokens for training (long replies lose their tail).
- The zero-shot base predicts "true" ~97% of the time; most of the fine-tune gain is unlearning that bias, which a larger base may not need.

## Licence and provenance

- Base model weights: Apache-2.0 (Qwen). LoRA adapter: derived from the data below; treat as internal until licensing is resolved for the corpus.
- Upstream traces (τ-bench, τ²-bench, AgentDojo) are MIT-licensed; locally curated/synthetic files have no stated licence and the repository has no LICENSE file (see DATASET_CARD).
- No human labels were used to train this adapter. Human-labelled batch-2 data (sheet ready, unrated) is reserved for audit validation and a future human-trained run.

## Maintenance

Retrain on human-labelled batch 2 when available; re-run the human cross-eval plus the balanced test; reject on regression vs. the lexical baseline. A new adapter ships only behind the assurance gate (ML4).
