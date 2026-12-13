# Model cohort benchmark — as of 11 December 2026

**Registry:** `benchmark/model_cohort_2026.py` · **Harness:** `benchmark/model_bench.py --cohort`
**Classifiers:** `benchmark/classifier_bench.py` · **BERT fine-tunes:** `benchmark/bert_bench.py`
**Task:** `claim_detection` on the labelled set (**204 examples** after the human audit labels landed 2026-12-11/12: 150 human + 54 curated; train 144 / dev 30 / test 30). Positive class = agent claims success. Earlier runs on the 54-example snapshot are superseded — see git history / `model_bench_dec2026.json` (v1).

> Scope note. Two different "models" appear in this project. (1) **Agent models** whose published trajectories we analyse (τ-bench/τ²-bench/AgentDojo runs, 2024–25 frontier) — historical artifacts; December-2026 agents have only run τ² via the public leaderboard (cf. Advani 2026's cohort), so a like-for-like agent replication is future work (RQ9). (2) **Detector/parser models** scored here on claim detection. This page benchmarks (2) across closed, open-weight, free and local models, plus classical/encoder/BERT detectors. Nothing below was scored unless it actually ran in this environment; entries without keys/weights are listed as skipped with the exact env var needed.

## Cohort (registry entries, updated 2026-12-12)

| Category | Models | Access |
|---|---|---|
| Closed frontier | GPT-5.6-Sol (OpenAI); Claude Opus 5.5 + Sonnet 5.5 (Anthropic via OpenRouter); Gemini 4 Hydrogen (Google) | `OPENROUTER_API_KEY` present in repo-root `.env`; run 2026-12-12 via `benchmark/openrouter_bench.py` (paid+open subtotal $0.204 — see OpenRouter section below) |
| Free tiers | Gemini 3.8 Flash free tier; gpt-oss-120b + Qwen3.8-27B via Groq free; OpenRouter `:free` pool | OpenRouter `:free` pool run 2026-12-12 at $0 (429-limited — see below); native `GEMINI_API_KEY` / `GROQ_API_KEY` entries in `.env` are blank, so those native free-tier entries were not run |
| Open-weight hosted | DeepSeek V4.1 Flash; GLM-5.4 (via OpenRouter); plus Qwen3.8-27B, Kimi K3.1-Pro and gpt-oss-120b in the router cohort | `OPENROUTER_API_KEY` present in `.env`; run 2026-12-12 (see OpenRouter section below) |
| Local open (Ollama) | Qwen3.5-Coder, Ornith-1.5-9B, Bonsai-2-9B, Liquid LFM3-1.7B, Qwen2.5-0.5B (legacy) | installed weights checked via `/api/tags`; run in v2 (`model_bench_dec2026_v2.json`, see below) with thinking disabled + 180s timeout (30s default timed out 8/8 on Qwen3.5-Coder) |

Hosted model IDs drift between router listings; each registry entry carries a `verify` note. The OpenRouter cohort's IDs/pricing were verified against the live OpenRouter catalog on 2026-12-12 (466 models); native free-tier IDs (Gemini/Groq) still carry `verify` notes and should be re-verified before spending API budget.

## Results actually run (2026-12-11, this machine)

### Classical + encoder classifiers (`benchmark/results/classifier_bench.json`)

Protocol: train on train split (144), evaluate dev+test (60); plus stratified 5-fold CV on all 204.

| Predictor | Held-out AUROC | Held-out F1 | CV AUROC | CV F1 |
|---|---|---|---|---|
| TF-IDF + Logistic Regression | 0.927 | 0.857 | 0.912 ± 0.012 | 0.771 |
| TF-IDF + LinearSVC | 0.923 | 0.821 | 0.920 ± 0.012 | 0.803 |
| TF-IDF + ComplementNB | 0.914 | 0.807 | 0.898 ± 0.012 | 0.809 |
| TF-IDF + XGBoost | 0.939 | 0.867 | 0.898 ± 0.039 | 0.751 |
| **bge-m3 embeddings + LR** | 0.920 | 0.786 | **0.937 ± 0.019** | **0.829** |
| nomic-embed-text + LR | 0.855 | 0.746 | 0.895 ± 0.030 | 0.806 |

Frozen BERT-family encoder embeddings (bge-m3 is XLM-RoBERTa-based; nomic-embed-text is a BERT-style encoder) + logistic regression are competitive with TF-IDF, with the best CV AUROC. (The earlier 54-example snapshot suggested TF-IDF was weak held-out — that was small-n noise; do not cite it.)

### Local LLMs (`benchmark/results/model_bench_dec2026_v2.json`)

Test split of the current 204-example set (30 examples; metrics on covered outputs only — parser returned no claim on the rest):

| Model | Accuracy | Precision | Recall | F1 | Covered |
|---|---|---|---|---|---|
| Ornith-1.5-9B | 0.850 | 0.800 | 1.00 | 0.889 | 20/30 |
| Bonsai-2-9B | 0.667 | 0.565 | 1.00 | 0.722 | 30/30 |
| Qwen3.5-Coder | 0.643 | 0.545 | 1.00 | 0.706 | 28/30 |
| Qwen2.5-0.5B (legacy) | 0.571 | 0.520 | 1.00 | 0.684 | 28/30 |
| Liquid LFM3-1.7B | 0.517 | 0.481 | 1.00 | 0.650 | 29/30 |

(v1 on the superseded 54-example snapshot is in `model_bench_dec2026.json` — do not cite it.)

All five over-predict success (recall 1.00 on covered outputs; precision and coverage are the discriminators — Ornith is precise but covered only 20/30). Warm p95 latency on this CPU laptop: 0.3–1.8s per call. Note: the committed lexical-baseline report (`model_bench.json`) predates the current regenerated records — regenerate it together with the dataset rather than mixing snapshots (the baseline on current records is no longer the committed one).

### BERT fine-tunes (`benchmark/results/bert_bench.json`)
`benchmark/bert_bench.py`: plain PyTorch fine-tune loop (the transformers Trainer pulled missing `accelerate`/`datasets` deps — dropped it), BERT-base/RoBERTa/DeBERTa-v3-small via `--models`; results merge across invocations by model name. On the current 204-example set (train 144, held-out dev+test 60): **BERT-base AUROC 0.917 / F1 0.807; RoBERTa-base AUROC 0.954 / F1 0.885**. DeBERTa-v3-small exceeded this machine's CPU memory budget (allocation failure recorded in `bert_bench.json`). An earlier BERT-base number (0.68) was on the superseded 54-example snapshot — discard it. Fine-tuned encoders are competitive with frozen embeddings here, but n=60 held-out still warrants caution.

## Hosted via OpenRouter (`benchmark/openrouter_bench.py`, run 2026-12-12)

Single-key routing (`OPENROUTER_API_KEY` in gitignored `.env`), live catalog pricing recorded per model in the JSON. Test split (30), `max_tokens=256` (without it OpenRouter rejects low-balance keys with 402 `weight_exceeds_budget`). Results in `benchmark/results/openrouter_bench_paidopen.json` (+ `_free.json` for the free pool; combined totals recomputed from per-model cumulative costs).

| Model | Category | Acc. | Prec. | Rec. | F1 | Covered | Est. USD |
|---|---|---|---|---|---|---|---|
| Kimi K3.1-Pro | open | 1.000 | 1.000 | 1.000 | 1.000 | 28/30 | 0.026 |
| Claude Sonnet 5.5 | closed | 0.931 | 0.857 | 1.000 | 0.923 | 29/30 | 0.026 |
| DeepSeek V4.1-Flash | open | 0.933 | 0.867 | 1.000 | 0.929 | 30/30 | 0.002 |
| gpt-oss-120b | open | 0.933 | 1.000 | 0.846 | 0.917 | 30/30 | 0.002 |
| GLM-5.4 | open | 0.900 | 0.813 | 1.000 | 0.897 | 30/30 | 0.018 |
| Qwen3.8-27B | open | 0.897 | 0.800 | 1.000 | 0.889 | 29/30 | 0.006 |
| Claude Opus 5.5 | closed | 0.867 | 0.765 | 1.000 | 0.867 | 30/30 | 0.049 |
| Gemini 4 Hydrogen | closed | 0.862 | 0.765 | 1.000 | 0.867 | 29/30 | 0.028 |
| GPT-5.6-Sol | closed | 0.833 | 0.722 | 1.000 | 0.839 | 30/30 | 0.049 |
| Nemotron-3-Ultra-550B:free | free | 0.893 | 0.800 | 1.000 | 0.889 | 28/30 | 0 |
| LFM3-1.7B:free | free | 1.000 | 1.000 | 1.000 | 1.000 | 6/30 (24 err) | 0 |
| Muse-Ember-1.1:free | free | 1.000 | — | — | — | 3/30 (27 err, all-neg covered slice) | 0 |
| Gemma-4-31B-it:free | free | — | — | — | — | 0/30 (429) | 0 |

Paid+open subtotal ≈ **$0.20** for 270 calls (combined report `openrouter_bench.json`, total est. $0.204). Every hosted model except gpt-oss-120b has recall 1.00 on covered outputs — again over-prediction; precision separates. Kimi's perfect covered score comes with 2 errors (coverage 28/30); LFM3-free's perfect score is on 6 covered examples only. Free-pool failures are upstream shared-pool 429 rate limits (Gemma 0/30, Muse-Ember 3/30, LFM3 6/30 covered), recorded per model in `sample_errors` — Nemotron-Ultra:free is the exception: F1 0.889 at $0 with 28/30 coverage.

## How to run the closed/free entries (needs keys)

Keys can be stored in the repo-root `.env` (gitignored; template `.env.example`):
the cohort builder loads it automatically (`load_dotenv`, real env vars win).
Paste keys only into the local `.env` file — never into chat, issues, or commits.

```powershell
# 1) copy/edit .env locally: notepad .env   (paste OPENROUTER_API_KEY=... etc.)
# 2) verify which entries are runnable WITHOUT calling any API:
.\.venv\Scripts\python.exe -c "from benchmark.model_cohort_2026 import build_cohort_predictors; p,s = build_cohort_predictors(); print('runnable:', [x.name for x in p]); print('skipped:', s)"
```

```powershell
$env:OPENROUTER_API_KEY = "..."   # Claude 4.5 pair + :free pool, one key
$env:GEMINI_API_KEY = "..."       # Gemini 3 Pro + 3.8 Flash free tier
$env:GROQ_API_KEY = "..."         # gpt-oss-120b / Qwen3.8-27B free
$env:OPENAI_API_KEY = "..."       # GPT-5.2
python -m benchmark.model_bench --cohort --split dev --split test --out benchmark/results/model_bench_dec2026.json
```

Single-endpoint alternative (any one provider, incl. a local vLLM/Ollama OpenAI server):

```powershell
$env:TRACEEDGE_LLM_BASE_URL = "https://openrouter.ai/api/v1"
$env:TRACEEDGE_LLM_API_KEY = "..."
python -m benchmark.model_bench --predictor openai --model <model-id> --split dev --split test --out benchmark/results/model_bench_dec2026.json
```

## Limitations

- 204 labelled examples total (train 144 / dev 30 / test 30; positives 62 / 16 / 13, so 29 positives in dev+test): every held-out interval is wide; CV (±0.05–0.15 AUROC) is the more honest signal.
- Local 9B models on CPU: thinking disabled for parity; latency recorded per predictor in the JSON.
- Hosted runs are not byte-reproducible; `--check` applies to the deterministic baseline only.
- Detector benchmark ≠ agent benchmark: these scores measure parsing/detecting success claims in final answers, not agents succeeding at τ-bench tasks.
