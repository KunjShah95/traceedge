"""Fine-tuned BERT-family benchmark for claim detection (ML2 companion).

Fine-tunes an encoder sequence classifier (default: BERT-base) on the
train split of the curated claim-detection set and evaluates
on dev+test. The actual split sizes are recorded dynamically in the
report (top-level ``n_train``/``n_dev_test`` and per-row). With this
few labels the held-out number is a smoke test of the recipe, not
evidence of generalization -- the meaningful
comparison at this scale is the frozen-encoder and TF-IDF track in
benchmark/classifier_bench.py. Re-run with more human labels (audit
sample completion) before drawing conclusions.

Requires the optional ML stack (not in requirements.txt for the core SDK):
    uv pip install --python .venv\\Scripts\\python.exe transformers torch

Usage::
    python -m benchmark.bert_bench
    python -m benchmark.bert_bench --models bert-base-uncased roberta-base microsoft/deberta-v3-small
    python -m benchmark.bert_bench --epochs 5 --models microsoft/deberta-v3-base
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from benchmark.dataset_manifest import REPO_ROOT
from benchmark.model_bench import load_claim_detection
from traceedge.grounding.metrics import detector_metrics

OUT_PATH = "benchmark/results/bert_bench.json"


def _metrics(y_true: list[bool], scores: list[float]) -> dict[str, Any]:
    pred = [s >= 0.5 for s in scores]
    m = detector_metrics(pred, y_true)
    out = {k: m[k] for k in ("tp", "fp", "fn", "tn", "precision", "recall", "f1")}
    try:
        from sklearn.metrics import roc_auc_score

        out["auroc"] = round(float(roc_auc_score(y_true, scores)), 4) if len(set(y_true)) == 2 else None
    except Exception:
        out["auroc"] = None
    out["accuracy"] = round(sum(p == t for p, t in zip(pred, y_true)) / len(y_true), 4) if y_true else None
    return out


def fine_tune_one(model_name: str, train, held, *, epochs: int, seed: int = 13):
    import random

    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    torch.manual_seed(seed)
    random.seed(seed)
    tokenizer = AutoTokenizer.from_pretrained(model_name)

    def encode(examples):
        texts = [e.input["text"][:2000] for e in examples]
        labels = [int(bool(e.label)) for e in examples]
        enc = tokenizer(texts, truncation=True, max_length=128, padding="max_length")
        enc["labels"] = labels
        return enc

    class DS(torch.utils.data.Dataset):
        def __init__(self, examples):
            self.enc = encode(examples)

        def __len__(self):
            return len(self.enc["input_ids"])

        def __getitem__(self, i):
            return {k: v[i] for k, v in self.enc.items()}

    model = AutoModelForSequenceClassification.from_pretrained(model_name, num_labels=2)
    # Plain PyTorch loop (no Trainer): avoids the datasets/accelerate deps
    # that transformers>=5 pulls in, same recipe (AdamW, lr 2e-5, batch 8).
    dataset = DS(train)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-5)
    loss_fn = torch.nn.CrossEntropyLoss()
    model.train()
    for _ in range(epochs):
        order = list(range(len(dataset)))
        random.shuffle(order)
        for start in range(0, len(order), 8):
            idx = order[start:start + 8]
            batch = {k: torch.tensor([dataset.enc[k][i] for i in idx]) for k in dataset.enc}
            labels = batch.pop("labels")
            optimizer.zero_grad()
            loss = loss_fn(model(**batch).logits, labels)
            loss.backward()
            optimizer.step()

    def predict(examples):
        texts = [e.input["text"][:2000] for e in examples]
        enc = tokenizer(texts, truncation=True, max_length=128, padding=True, return_tensors="pt")
        with torch.no_grad():
            logits = model(**enc).logits
        probs = torch.softmax(logits, dim=-1)[:, 1].tolist()
        return probs

    return _metrics([bool(e.label) for e in held], predict(held))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fine-tuned BERT-family claim-detection benchmark.")
    parser.add_argument("--models", nargs="+", default=["bert-base-uncased"],
                        help="HF model ids (default: bert-base-uncased)")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except ImportError as exc:
        print(f"BERT stack not installed ({exc}). Install with:\n"
              "  uv pip install --python .venv\\Scripts\\python.exe transformers torch")
        return 2

    examples = load_claim_detection(args.root)
    train = [e for e in examples if e.split == "train"]
    held = [e for e in examples if e.split in ("dev", "test")]
    results = []
    for model_name in args.models:
        started = time.perf_counter()
        try:
            metrics = fine_tune_one(model_name, train, held, epochs=args.epochs)
            results.append({"model": model_name, "epochs": args.epochs,
                            "n_train": len(train), "n_dev_test": len(held),
                            "protocol": (
                                f"fine-tune on train split ({len(train)}), "
                                f"evaluate dev+test ({len(held)}); "
                                "n too small for generalization claims"
                            ),
                            "held_out_dev_test": metrics,
                            "seconds": round(time.perf_counter() - started, 2)})
        except Exception as exc:
            results.append({"model": model_name,
                            "n_train": len(train), "n_dev_test": len(held),
                            "error": f"{type(exc).__name__}: {exc}"})

    report = {
        "task": "claim_detection",
        "protocol": (
            f"fine-tune on train split ({len(train)}), "
            f"evaluate dev+test ({len(held)}); "
            "n too small for generalization claims"
        ),
        "n_train": len(train), "n_dev_test": len(held),
        "results": results,
    }
    out = args.out or (args.root / OUT_PATH)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Merge with any existing report so per-model invocations accumulate
    # instead of overwriting (new rows win by model name).
    if out.exists():
        try:
            previous = json.loads(out.read_text(encoding="utf-8"))
            if not isinstance(previous, dict):
                raise TypeError("previous bert_bench report is not a JSON object")
            previous_results = previous.get("results", [])
            if not isinstance(previous_results, list):
                raise TypeError("previous bert_bench 'results' is not a list")
            by_model = {
                row.get("model"): row
                for row in previous_results
                if isinstance(row, dict)
            }
            for row in results:
                existing = by_model.get(row.get("model"))
                # An error row must not overwrite a previously good row
                # for the same model (e.g. a transient CPU/OOM failure on
                # re-run would otherwise destroy a valid earlier result).
                if "error" in row and existing is not None and "error" not in existing:
                    continue
                by_model[row.get("model")] = row
            report["results"] = sorted(by_model.values(), key=lambda r: str(r.get("model")))
        except (json.JSONDecodeError, AttributeError, TypeError):
            pass
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for row in results:
        if "error" in row:
            print(f"{row['model']}: ERROR {row['error']}")
        else:
            m = row["held_out_dev_test"]
            print(f"{row['model']}: AUROC={m['auroc']} F1={m['f1']} P={m['precision']} R={m['recall']} ({row['seconds']}s)")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
