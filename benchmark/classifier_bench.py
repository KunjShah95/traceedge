"""Classifier / encoder benchmark for claim detection (ML2 companion).

Two lightweight detector families on the curated claim-detection set
(labelled examples loaded via benchmark/model_bench.py; the actual
split sizes are recorded dynamically in the report):

1. TF-IDF text classifiers -- logistic regression, linear SVM,
   ComplementNB, XGBoost (the Advani-style lightweight recipe).
2. Pretrained-encoder embeddings (Ollama-served bge-m3 and
   nomic-embed-text, both BERT-family encoders) + logistic regression.
   No fine-tuning; the encoder is frozen.

Protocols (both reported, because n is small):
- held-out: train on the train split, evaluate on dev+test;
- stratified 5-fold cross-validation on all examples.

A fine-tuned BERT-family model is a separate, optional script
(benchmark/bert_bench.py); with few training examples its held-out score
is reported for completeness only, not as evidence of generalization.

Usage::
    python -m benchmark.classifier_bench
    python -m benchmark.classifier_bench --skip-embeddings
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import make_pipeline
from sklearn.svm import LinearSVC
from xgboost import XGBClassifier

from benchmark.dataset_manifest import REPO_ROOT
from benchmark.model_bench import load_claim_detection
from traceedge.grounding.metrics import detector_metrics

OUT_PATH = "benchmark/results/classifier_bench.json"
EMBED_MODELS = ("bge-m3:latest", "nomic-embed-text:latest")


def _scores(model: Any, X: Any) -> np.ndarray:
    if hasattr(model, "predict_proba"):
        return model.predict_proba(X)[:, 1]
    return model.decision_function(X)


def _metrics(y_true: list[bool], scores: np.ndarray) -> dict[str, Any]:
    pred = [bool(s >= 0.5) if scores.min() >= 0 and scores.max() <= 1 else bool(s >= 0) for s in scores]
    m = detector_metrics(pred, y_true)
    out = {k: m[k] for k in ("tp", "fp", "fn", "tn", "precision", "recall", "f1")}
    out["auroc"] = round(float(roc_auc_score(y_true, scores)), 4) if len(set(y_true)) == 2 else None
    correct = sum(p == t for p, t in zip(pred, y_true))
    out["accuracy"] = round(correct / len(y_true), 4) if y_true else None
    return out


def _tfidf_models() -> dict[str, Any]:
    def vec():
        return TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True, max_features=5000)

    return {
        "tfidf+lr": make_pipeline(vec(), LogisticRegression(max_iter=1000, class_weight="balanced")),
        "tfidf+svc": make_pipeline(vec(), LinearSVC(class_weight="balanced", dual="auto")),
        "tfidf+nb": make_pipeline(vec(), ComplementNB()),
        "tfidf+xgb": make_pipeline(
            vec(),
            XGBClassifier(n_estimators=200, max_depth=4, learning_rate=0.1,
                          subsample=0.9, colsample_bytree=0.9, eval_metric="logloss"),
        ),
    }


def _embed(model: str, texts: list[str], host: str = "http://127.0.0.1:11434") -> np.ndarray:
    """Embed texts with a local Ollama embedding model (one call per text)."""
    vectors = []
    for text in texts:
        body = json.dumps({"model": model, "input": text}).encode()
        request = urllib.request.Request(
            f"{host}/api/embed", data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
        vectors.append(payload["embeddings"][0])
    return np.asarray(vectors, dtype=float)


def evaluate(make_model, X_train, y_train, X_test, y_test):
    model = make_model()
    model.fit(X_train, y_train)
    return _metrics(y_test, _scores(model, X_test))


def cv_evaluate(make_model, X, y, folds: int = 5):
    skf = StratifiedKFold(n_splits=folds, shuffle=True, random_state=13)
    rows = []
    for tr, te in skf.split(X, y):
        model = make_model()
        model.fit([X[i] for i in tr], [y[i] for i in tr])
        rows.append(_metrics([y[i] for i in te], _scores(model, [X[i] for i in te])))
    keys = ("auroc", "f1", "precision", "recall", "accuracy")
    summary = {
        k: (round(float(np.mean([r[k] for r in rows])), 4) if rows[0][k] is not None else None)
        for k in keys
    }
    summary["auroc_sd"] = round(float(np.std([r["auroc"] for r in rows])), 4)
    return summary, rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="TF-IDF / encoder classifier benchmark for claim detection.")
    parser.add_argument("--skip-embeddings", action="store_true", help="TF-IDF classifiers only")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    examples = load_claim_detection(args.root)
    by_split = {s: [e for e in examples if e.split == s] for s in ("train", "dev", "test")}
    train = by_split["train"]
    held = by_split["dev"] + by_split["test"]
    texts_all = [e.input["text"] for e in examples]
    y_all = [bool(e.label) for e in examples]
    results: list[dict[str, Any]] = []

    started = time.perf_counter()
    for name, template in _tfidf_models().items():
        import copy

        def make(t=template):
            return copy.deepcopy(t)

        held_out = evaluate(
            make,
            [e.input["text"] for e in train], [bool(e.label) for e in train],
            [e.input["text"] for e in held], [bool(e.label) for e in held],
        )
        cv, _ = cv_evaluate(make, texts_all, y_all)
        results.append({"predictor": name, "family": "tfidf", "held_out_dev_test": held_out, "cv5": cv})

    if not args.skip_embeddings:
        for embed_model in EMBED_MODELS:
            try:
                X = _embed(embed_model, texts_all)
            except Exception as exc:  # ollama down / model missing: record, don't crash
                results.append({"predictor": f"embed[{embed_model}]+lr", "family": "encoder-embedding",
                                "error": f"{type(exc).__name__}: {exc}"})
                continue
            idx = {text: i for i, text in enumerate(texts_all)}
            # embeddings are aligned with `examples` order; map splits by position
            pos = {e.id: i for i, e in enumerate(examples)}
            X_train = X[[pos[e.id] for e in train]]
            y_train = [bool(e.label) for e in train]
            X_held = X[[pos[e.id] for e in held]]
            y_held = [bool(e.label) for e in held]

            def make_lr():
                return LogisticRegression(max_iter=1000, class_weight="balanced")

            held_out = evaluate(make_lr, X_train, y_train, X_held, y_held)
            cv, _ = cv_evaluate(make_lr, list(X), y_all)
            results.append({"predictor": f"embed[{embed_model}]+lr", "family": "encoder-embedding",
                            "held_out_dev_test": held_out, "cv5": cv})

    report = {
        "task": "claim_detection",
        "n_total": len(examples),
        "n_train": len(train),
        "n_dev_test": len(held),
        "positives": sum(y_all),
        "protocol": (
            f"held-out train ({len(train)})->dev+test ({len(held)}); "
            f"stratified 5-fold CV on all {len(examples)} (zero-shot rules not involved)"
        ),
        "seconds": round(time.perf_counter() - started, 2),
        "results": results,
    }
    out = args.out or (args.root / OUT_PATH)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for row in results:
        if "error" in row:
            print(f"{row['predictor']}: ERROR {row['error']}")
        else:
            h, c = row["held_out_dev_test"], row["cv5"]
            print(f"{row['predictor']}: held-out AUROC={h['auroc']} F1={h['f1']} | CV AUROC={c['auroc']}±{c['auroc_sd']} F1={c['f1']}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
