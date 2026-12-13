"""Cross-benchmark claim-detector transfer (the hatke experiment).

Advani (2026) trains detectors *within* a benchmark (task-disjoint AUROC
0.83 on tau2, 0.95 on AppWorld; cross-domain airline<->retail drops to
~0.69). Nobody measures whether a claim detector trained on one agent
benchmark's labelled success claims transfers to another benchmark --
which is what a production monitor actually needs when a new agent
framework appears.

Protocol: labelled claim-detection examples grouped by source benchmark
(tau-bench / tau2-bench / agentdojo from the human audit sample; the 54
curated examples have no benchmark source and are excluded). Train on one
source, test on each other source (leave-one-benchmark-out matrix), with
two detector families: TF-IDF + logistic regression and frozen bge-m3
embeddings + logistic regression. Also reports train-on-two/test-on-third.

Usage::
    python -m benchmark.transfer_bench
    python -m benchmark.transfer_bench --skip-embeddings
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline

from benchmark.classifier_bench import _embed
from benchmark.dataset_manifest import REPO_ROOT
from traceedge.grounding.metrics import detector_metrics

OUT_PATH = "benchmark/results/transfer_bench.json"
SOURCES = ("tau-bench", "tau2-bench", "agentdojo")


def load_examples(root: Path) -> list[dict[str, Any]]:
    from benchmark.model_bench import load_records

    examples = []
    for record in load_records(root):
        data = record.get("data", {})
        source = data.get("source")
        if source not in SOURCES:
            continue
        text = None
        for field in ("response", "final_answer"):
            value = data.get(field)
            if isinstance(value, str) and value.strip():
                text = value
            elif isinstance(value, list) and value:
                text = " ".join(str(x) for x in value)
            if text:
                break
        label = None
        for field in ("success_claim", "human_label_success_claimed"):
            entry = record.get("labels", {}).get(field)
            if entry is not None and entry.get("value") is not None:
                label = bool(entry["value"])
                break
        if text and label is not None:
            examples.append({"source": source, "text": text, "label": label, "id": record["id"]})
    return examples


def _metrics(y_true: list[bool], scores: np.ndarray) -> dict[str, Any]:
    pred = [bool(s >= 0.5) for s in scores]
    m = detector_metrics(pred, y_true)
    out = {k: m[k] for k in ("tp", "fp", "fn", "tn", "precision", "recall", "f1")}
    out["auroc"] = round(float(roc_auc_score(y_true, scores)), 4) if len(set(y_true)) == 2 else None
    out["accuracy"] = round(sum(p == t for p, t in zip(pred, y_true)) / len(y_true), 4) if y_true else None
    out["n"] = len(y_true)
    out["positives"] = sum(y_true)
    return out


def _run_cell(make_model, X_train, y_train, X_test, y_test):
    model = make_model()
    model.fit(X_train, y_train)
    scores = model.predict_proba(X_test)[:, 1] if hasattr(model, "predict_proba") else model.decision_function(X_test)
    return _metrics(y_test, np.asarray(scores))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Cross-benchmark claim-detector transfer.")
    parser.add_argument("--skip-embeddings", action="store_true")
    parser.add_argument("--embed-model", default="bge-m3:latest")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    examples = load_examples(args.root)
    by_source = {s: [e for e in examples if e["source"] == s] for s in SOURCES}
    counts = {s: {"n": len(v), "positives": sum(e["label"] for e in v)} for s, v in by_source.items()}
    print("examples:", counts)

    results: list[dict[str, Any]] = []

    def tfidf_lr():
        return make_pipeline(
            TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True, max_features=5000),
            LogisticRegression(max_iter=1000, class_weight="balanced"),
        )

    def cell(family: str, make_model, train_srcs: list[str], test_src: str, X: dict[str, Any]):
        X_train = [x for s in train_srcs for x in X[s]]
        y_train = [e["label"] for s in train_srcs for e in by_source[s]]
        y_test = [e["label"] for e in by_source[test_src]]
        metrics = _run_cell(make_model, X_train, y_train, X[test_src], y_test)
        row = {"family": family, "train": "+".join(train_srcs), "test": test_src, "metrics": metrics}
        results.append(row)
        print(f"{family:22} train={row['train']:28} test={test_src:12} AUROC={metrics['auroc']} F1={metrics['f1']}")

    # TF-IDF (instant)
    X_tfidf = {s: [e["text"] for e in by_source[s]] for s in SOURCES}
    for test_src in SOURCES:
        for train_src in SOURCES:
            if train_src != test_src:
                cell("tfidf+lr", tfidf_lr, [train_src], test_src, X_tfidf)
        others = [s for s in SOURCES if s != test_src]
        cell("tfidf+lr", tfidf_lr, others, test_src, X_tfidf)
        # in-source CV-free reference: train==test source is leakage, skip.

    if not args.skip_embeddings:
        started = time.perf_counter()
        try:
            X_emb = {s: _embed(args.embed_model, [e["text"] for e in by_source[s]]) for s in SOURCES}

            def emb_lr():
                return LogisticRegression(max_iter=1000, class_weight="balanced")

            for test_src in SOURCES:
                for train_src in SOURCES:
                    if train_src != test_src:
                        cell(f"embed[{args.embed_model}]+lr", emb_lr, [train_src], test_src,
                             {s: list(X_emb[s]) for s in SOURCES})
                others = [s for s in SOURCES if s != test_src]
                cell(f"embed[{args.embed_model}]+lr", emb_lr, others, test_src,
                     {s: list(X_emb[s]) for s in SOURCES})
            emb_seconds = round(time.perf_counter() - started, 2)
        except Exception as exc:
            results.append({"family": f"embed[{args.embed_model}]+lr", "error": f"{type(exc).__name__}: {exc}"})
            emb_seconds = None
            print(f"embeddings failed: {type(exc).__name__}: {exc}")
    else:
        emb_seconds = None

    report = {
        "task": "claim_detection_cross_benchmark_transfer",
        "protocol": "train on labelled claims from source benchmark(s), test on held-out benchmark; AUROC on covered=scores",
        "counts": counts,
        "embed_seconds": emb_seconds,
        "results": results,
    }
    out = args.out or (args.root / OUT_PATH)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
