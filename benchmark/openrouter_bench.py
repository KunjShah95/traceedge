"""OpenRouter cohort benchmark for claim detection (2026-12-12).

Runs every model through one OpenAI-compatible endpoint
(https://openrouter.ai/api/v1) using OPENROUTER_API_KEY (from the
environment or the gitignored repo-root .env). Model IDs and per-token
pricing are fetched live from the OpenRouter catalog at run time, so the
report records exactly which snapshots/prices were used.

Cohort (latest per family as listed 2026-12-12):
  closed : openai/gpt-5.6-sol, anthropic/claude-opus-5.5,
           anthropic/claude-sonnet-5.5, google/gemini-4-hydrogen
  open   : deepseek/deepseek-v4.1-flash, z-ai/glm-5.4, qwen/qwen3.8-27b,
           moonshotai/kimi-k3.1-pro, openai/gpt-oss-120b
  free   : google/gemma-4-31b-it:free, nvidia/nemotron-3-ultra-550b-a55b:free,
           liquid/lfm-3-1.7b:free, meta/muse-ember-1.1:free

Usage::
    python -m benchmark.openrouter_bench                 # test split, all models
    python -m benchmark.openrouter_bench --smoke         # 2 examples/model
    python -m benchmark.openrouter_bench --split dev --split test
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from benchmark.dataset_manifest import REPO_ROOT
from benchmark.model_bench import (
    CHAT_SYSTEM,
    load_claim_detection,
    run_benchmark,
)
from benchmark.model_cohort_2026 import load_dotenv

CATALOG_URL = "https://openrouter.ai/api/v1/models"
BASE_URL = "https://openrouter.ai/api/v1"
OUT_PATH = "benchmark/results/openrouter_bench.json"

COHORT: list[dict[str, str]] = [
    {"model_id": "openai/gpt-5.6-sol", "category": "closed"},
    {"model_id": "anthropic/claude-opus-5.5", "category": "closed"},
    {"model_id": "anthropic/claude-sonnet-5.5", "category": "closed"},
    {"model_id": "google/gemini-4-hydrogen", "category": "closed"},
    {"model_id": "deepseek/deepseek-v4.1-flash", "category": "open"},
    {"model_id": "z-ai/glm-5.4", "category": "open"},
    {"model_id": "qwen/qwen3.8-27b", "category": "open"},
    {"model_id": "moonshotai/kimi-k3.1-pro", "category": "open"},
    {"model_id": "openai/gpt-oss-120b", "category": "open"},
    {"model_id": "google/gemma-4-31b-it:free", "category": "free"},
    {"model_id": "nvidia/nemotron-3-ultra-550b-a55b:free", "category": "free"},
    {"model_id": "liquid/lfm-3-1.7b:free", "category": "free"},
    {"model_id": "meta/muse-ember-1.1:free", "category": "free"},
]


def total_est_cost_usd(results: list[dict[str, Any]], predictors: Any = ()) -> float:
    """Total estimated cost across completed *and* checkpoint-resumed rows.

    Each row's ``est_cost_usd_cumulative`` is cumulative per predictor up to
    that split, so per model the maximum row value (never a plain row sum,
    which would double-count multi-split runs) is that model's total. Live
    predictors are folded in by the same max, so models resumed from a
    checkpoint -- whose in-memory ``est_cost_usd`` is still $0 -- contribute
    their recorded cumulative cost instead of $0.
    """
    per_model: dict[str, float] = {}
    for row in results or []:
        model_id = row.get("model_id") or row.get("predictor", "")
        try:
            cost = float(row.get("est_cost_usd_cumulative") or 0)
        except (TypeError, ValueError):
            continue
        per_model[model_id] = max(per_model.get(model_id, 0.0), cost)
    for predictor in predictors or ():
        model_id = getattr(predictor, "model_id", "") or getattr(predictor, "name", "")
        try:
            cost = float(getattr(predictor, "est_cost_usd", 0.0) or 0)
        except (TypeError, ValueError):
            continue
        per_model[model_id] = max(per_model.get(model_id, 0.0), cost)
    return round(sum(per_model.values()), 6)


def fetch_catalog() -> dict[str, dict[str, Any]]:
    with urllib.request.urlopen(CATALOG_URL, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
    return {m["id"]: m for m in data.get("data", [])}


class RouterPredictor:
    """OpenAI-compatible predictor with per-call token accounting + retry."""

    def __init__(self, model_id: str, api_key: str, pricing: dict[str, Any]):
        self.model_id = model_id
        self.api_key = api_key
        self.pricing = pricing
        self.name = f"openrouter:{model_id}"
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.est_cost_usd = 0.0
        self.sample_errors: list[str] = []

    def _call(self, example) -> tuple[bool, int, int]:
        payload = {
            "model": self.model_id,
            "temperature": 0,
            # Without max_tokens OpenRouter estimates worst-case cost and
            # rejects low-balance keys with 402 weight_exceeds_budget.
            "max_tokens": 256,
            "messages": [
                {"role": "system", "content": CHAT_SYSTEM},
                {"role": "user", "content": example.input.get("text", "")},
            ],
        }
        last_exc: Exception | None = None
        for _attempt in range(3):
            try:
                request = urllib.request.Request(
                    f"{BASE_URL}/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json",
                             "Authorization": f"Bearer {self.api_key}"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=120) as response:
                    body = json.loads(response.read().decode("utf-8"))
                usage = body.get("usage", {}) or {}
                parsed = json.loads(body["choices"][0]["message"]["content"])
                return (bool(parsed["success_claimed"]),
                        int(usage.get("prompt_tokens", 0)),
                        int(usage.get("completion_tokens", 0)))
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code == 429:
                    time.sleep(min(20, 5 * (2 ** _attempt)))
                    continue
                raise
            except Exception as exc:  # network / parse: retry once more
                last_exc = exc
                time.sleep(2)
        raise RuntimeError(f"{type(last_exc).__name__}: {last_exc}")

    def predict(self, example):
        from benchmark.model_bench import Prediction

        try:
            ok, ptoks, ctoks = self._call(example)
        except Exception as exc:
            if len(self.sample_errors) < 3:
                self.sample_errors.append(str(exc)[:300])
            return Prediction(output=None, error=str(exc)[:300])
        self.prompt_tokens += ptoks
        self.completion_tokens += ctoks
        self.est_cost_usd += ptoks * float(self.pricing.get("prompt", 0)) + ctoks * float(self.pricing.get("completion", 0))
        return Prediction(output=ok, tokens=ptoks + ctoks)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="OpenRouter cohort benchmark (claim detection).")
    parser.add_argument("--split", action="append", choices=("train", "dev", "test"), help="repeatable; default test")
    parser.add_argument("--smoke", action="store_true", help="only the first 2 examples per split")
    parser.add_argument("--models", nargs="*", default=None, help="subset of model ids")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    loaded = load_dotenv()
    import os

    api_key = os.getenv("OPENROUTER_API_KEY", "")
    if not api_key:
        print("OPENROUTER_API_KEY not set (env or .env). Paste it into the gitignored "
              ".env at repo root -- see .env.example. Not printing any secret values.")
        return 2
    print(f"OpenRouter key loaded from: {loaded or ['environment']}")

    catalog = fetch_catalog()
    cohort = [c for c in COHORT if not args.models or c["model_id"] in args.models]
    missing = [c["model_id"] for c in cohort if c["model_id"] not in catalog]
    if missing:
        print(f"WARNING not in live catalog (skipped): {missing}")
        cohort = [c for c in cohort if c["model_id"] in catalog]

    splits = tuple(args.split or ("test",))
    examples = [e for e in load_claim_detection(args.root) if e.split in splits]
    if args.smoke:
        by_split: dict[str, list] = {}
        for e in examples:
            by_split.setdefault(e.split, [])
            if len(by_split[e.split]) < 2:
                by_split[e.split].append(e)
        examples = [e for group in by_split.values() for e in group]

    predictors = [
        RouterPredictor(c["model_id"], api_key, catalog[c["model_id"]].get("pricing", {}))
        for c in cohort
    ]

    # run_benchmark filters by split internally from the task loader, so for
    # --smoke we temporarily monkeypatch via a filtered root is overkill:
    # instead run per-predictor manually reusing its scoring.
    from benchmark.model_bench import score_predictions

    out = args.out or (args.root / OUT_PATH)
    out.parent.mkdir(parents=True, exist_ok=True)

    def checkpoint(partial: bool) -> None:
        # Incremental write after every model-split: a killed/hung run must
        # not lose completed models (learned the hard way, 2026-12-12).
        payload = {
            "bench": "openrouter_cohort",
            "as_of": "2026-12-12",
            "endpoint": BASE_URL,
            "key_source": loaded or ["environment"],
            "splits": list(splits),
            "smoke": bool(args.smoke),
            "partial": partial,
            "catalog_size": len(catalog),
            "missing_from_catalog": missing,
            "total_est_cost_usd": total_est_cost_usd(results, predictors),
            "results": results,
        }
        out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # Merge-on-load: resume appends to an existing checkpoint instead of
    # overwriting models completed by an earlier (possibly killed) run.
    results_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    if out.exists() and not args.smoke:
        try:
            previous = json.loads(out.read_text(encoding="utf-8"))
            for row in previous.get("results", []):
                results_by_key[(row.get("model_id", ""), row.get("split", ""))] = row
            if results_by_key:
                print(f"resuming: {len(results_by_key)} existing result(s) kept in {out}")
        except (json.JSONDecodeError, AttributeError):
            pass
    results: list[dict[str, Any]] = list(results_by_key.values())
    for predictor in predictors:
        for split in splits:
            subset = [e for e in examples if e.split == split]
            if not subset:
                continue
            if not args.smoke and (predictor.model_id, split) in results_by_key:
                print(f"{predictor.model_id} [{split}] already in checkpoint, skipping", flush=True)
                continue
            predictions, latencies = [], []
            for example in subset:
                started = time.perf_counter()
                predictions.append(predictor.predict(example))
                latencies.append(time.perf_counter() - started)
            metrics = score_predictions(subset, predictions, latencies)
            entry = next(c for c in cohort if c["model_id"] == predictor.model_id)
            results_by_key[(predictor.model_id, split)] = {
                "task": "claim_detection",
                "predictor": predictor.name,
                "model_id": predictor.model_id,
                "category": entry["category"],
                "split": split,
                "pricing_per_token": catalog[predictor.model_id].get("pricing", {}),
                "context_length": catalog[predictor.model_id].get("context_length"),
                "prompt_tokens": predictor.prompt_tokens,
                "completion_tokens": predictor.completion_tokens,
                "est_cost_usd_cumulative": round(predictor.est_cost_usd, 6),
                "sample_errors": predictor.sample_errors,
                "metrics": metrics,
            }
            results = list(results_by_key.values())
            m = metrics
            print(f"{predictor.model_id} [{split}] n={m['n']}/{m['examples']} cov={m['coverage']} "
                  f"acc={m['accuracy']} P={m['precision']} R={m['recall']} F1={m['f1']} "
                  f"err={m['errors']} est=${predictor.est_cost_usd:.4f}", flush=True)
            checkpoint(partial=True)

    checkpoint(partial=False)
    print(f"total est. cost ${total_est_cost_usd(results, predictors):.4f}; wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
