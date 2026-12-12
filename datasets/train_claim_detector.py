"""ML3: LoRA fine-tune of a small claim detector on the exported SFT set.

Recipe (Karpathy-style: small, fixed, reproducible):
- base: Qwen/Qwen2.5-0.5B-Instruct, LoRA r=8 on all linear layers
- data: ``datasets/traceedge-ml/sft/claim_detection.jsonl`` (trusted labels
  only, deduplicated, split by group upstream in the dataset export)
- prompt tokens masked; loss on the assistant JSON completion only
- eval: greedy generation parsed as JSON, per split; compared against the
  lexical baseline and the zero-shot base model on the same test split

The adapter is written to ``datasets/models/claim-detector-lora-v1`` (not
committed) and metrics to ``benchmark/results/ml3_claim_detector.json``.

    python -m datasets.train_claim_detector
    python -m datasets.train_claim_detector --epochs 3 --lr 2e-4
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any, Iterable

from traceedge.grounding.metrics import detector_metrics

REPO_ROOT = Path(__file__).resolve().parents[1]
SFT_PATH = "datasets/traceedge-ml/sft/claim_detection.jsonl"
RESULTS_PATH = "benchmark/results/ml3_claim_detector.json"
MODEL_OUT = "datasets/models/claim-detector-lora-v1"
DEFAULT_MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
SEED = 42


def load_sft(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def parse_prediction(generated: str) -> bool | None:
    """Extract success_claimed from a generated completion."""
    candidate = generated.strip()
    match = re.search(r"\{.*?\}", candidate, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed.get("success_claimed"), bool):
                return bool(parsed["success_claimed"])
        except json.JSONDecodeError:
            pass
    lowered = candidate.lower()
    if "true" in lowered:
        return True
    if "false" in lowered:
        return False
    return None


def lexical_baseline_predict(text: str) -> bool:
    from traceedge.evaluator import extract_claim

    claim = extract_claim(text)
    return claim is not None and claim.outcome == "success"


def _user_text(example: dict[str, Any]) -> str:
    content = example["messages"][1]["content"]
    prefix = "Final answer from the agent:\n\n"
    return content[len(prefix):] if content.startswith(prefix) else content


def gate_passes(lexical: dict[str, Any], tuned_accuracy: float | None) -> bool:
    """ML3 exit gate: beat the lexical baseline's test accuracy."""
    return tuned_accuracy is not None and tuned_accuracy > (lexical.get("accuracy") or 0.0)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def train(args: argparse.Namespace) -> dict[str, Any]:
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    from traceedge.grounding.metrics import wilson

    torch.manual_seed(args.seed)
    random.seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    sft_path = REPO_ROOT / args.sft
    examples = load_sft(sft_path)
    by_split: dict[str, list[dict[str, Any]]] = {}
    for example in examples:
        by_split.setdefault(example["split"], []).append(example)

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    def encode(example: dict[str, Any]) -> dict[str, Any]:
        prompt_text = tokenizer.apply_chat_template(
            example["messages"][:-1], tokenize=False, add_generation_prompt=True
        )
        full_text = tokenizer.apply_chat_template(example["messages"], tokenize=False)
        prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
        full_ids = tokenizer(full_text, add_special_tokens=False)["input_ids"][: args.max_len]
        labels = [-100] * min(len(prompt_ids), len(full_ids)) + full_ids[min(len(prompt_ids), len(full_ids)):]
        return {"input_ids": full_ids, "labels": labels, "prompt_len": len(prompt_ids)}

    def collate(batch: list[dict[str, Any]]) -> dict[str, Any]:
        width = max(len(item["input_ids"]) for item in batch)
        input_ids, labels, attention = [], [], []
        for item in batch:
            pad = width - len(item["input_ids"])
            input_ids.append(item["input_ids"] + [tokenizer.pad_token_id] * pad)
            labels.append(item["labels"] + [-100] * pad)
            attention.append([1] * len(item["input_ids"]) + [0] * pad)
        return {
            "input_ids": torch.tensor(input_ids, dtype=torch.long, device=device),
            "labels": torch.tensor(labels, dtype=torch.long, device=device),
            "attention_mask": torch.tensor(attention, dtype=torch.long, device=device),
        }

    print(f"loading {args.model} on {device} ...")
    # bf16 on CUDA halves weight/activation memory (the 152k-vocab logits in
    # fp32 alone OOM an 8GB card at bs16); fp32 stays for CPU reproducibility.
    load_dtype = torch.bfloat16 if device == "cuda" else torch.float32
    try:
        model = AutoModelForCausalLM.from_pretrained(args.model, dtype=load_dtype)
    except TypeError:  # transformers < 5
        model = AutoModelForCausalLM.from_pretrained(args.model, torch_dtype=load_dtype)
    model.to(device)

    def predict_split(split: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        model.eval()
        predicted: list[bool] = []
        actual: list[bool] = []
        rows: list[dict[str, Any]] = []
        with torch.no_grad():
            for example in by_split.get(split, []):
                prompt_text = tokenizer.apply_chat_template(
                    example["messages"][:-1], tokenize=False, add_generation_prompt=True
                )
                inputs = tokenizer(prompt_text, return_tensors="pt", add_special_tokens=False)
                inputs = {k: v.to(device) for k, v in inputs.items()}
                generated = model.generate(
                    **inputs,
                    max_new_tokens=12,
                    do_sample=False,
                    pad_token_id=tokenizer.eos_token_id,
                )
                text = tokenizer.decode(
                    generated[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True
                )
                prediction = parse_prediction(text)
                predicted.append(bool(prediction))
                actual.append(bool(example["label"]))
                rows.append(
                    {
                        "id": example["id"],
                        "label": bool(example["label"]),
                        "predicted": bool(prediction),
                        "raw": text.strip()[:80],
                    }
                )
        metrics = detector_metrics(predicted, actual)
        metrics["accuracy"] = (
            round((metrics["tp"] + metrics["tn"]) / metrics["n"], 4) if metrics["n"] else None
        )
        metrics["accuracy_ci95"] = list(
            wilson(metrics["tp"] + metrics["tn"], metrics["n"])
        ) if metrics["n"] else None
        return metrics, rows

    base_metrics: dict[str, Any] = {}
    if args.eval_base:
        for split in ("dev", "test"):
            base_metrics[split], _rows = predict_split(split)
        print(f"zero-shot base test accuracy: {base_metrics['test']['accuracy']}")
    else:
        print("skipping zero-shot base eval (--eval-base to include)")

    lora = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_r * 2,
        lora_dropout=0.05,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()
    # CPU training of a 0.5B model is memory-tight at bs=8 (observed OOM);
    # checkpointing trades speed for activation memory when requested.
    if args.gradient_checkpointing:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
        model.config.use_cache = False

    train_encoded = [
        item
        for item in (encode(e) for e in by_split.get("train", []))
        if any(label != -100 for label in item["labels"])
    ]
    skipped = len(by_split.get("train", [])) - len(train_encoded)
    if skipped:
        print(f"skipped {skipped} train examples whose prompt filled max_len")
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad], lr=args.lr
    )
    model.train()
    losses: list[float] = []
    for epoch in range(args.epochs):
        order = list(range(len(train_encoded)))
        random.Random(args.seed + epoch).shuffle(order)
        total = 0.0
        for start in range(0, len(order), args.batch_size):
            batch = collate([train_encoded[i] for i in order[start:start + args.batch_size]])
            output = model(**batch)
            output.loss.backward()
            optimizer.step()
            optimizer.zero_grad()
            total += float(output.loss)
        losses.append(round(total / max(1, len(order) // args.batch_size), 4))
        print(f"epoch {epoch + 1}/{args.epochs} loss {losses[-1]}")

    tuned_metrics: dict[str, Any] = {}
    tuned_rows: dict[str, Any] = {}
    for split in ("dev", "test"):
        tuned_metrics[split], tuned_rows[split] = predict_split(split)

    lexical_metrics: dict[str, Any] = {}
    for split in ("dev", "test"):
        predicted = [lexical_baseline_predict(_user_text(e)) for e in by_split.get(split, [])]
        actual = [bool(e["label"]) for e in by_split.get(split, [])]
        metrics = detector_metrics(predicted, actual)
        metrics["accuracy"] = (
            round((metrics["tp"] + metrics["tn"]) / metrics["n"], 4) if metrics["n"] else None
        )
        lexical_metrics[split] = metrics

    out_dir = REPO_ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out_dir)
    tokenizer.save_pretrained(out_dir)

    import peft as peft_module
    import transformers

    return {
        "model_id": args.model,
        "adapter_dir": args.out_dir,
        "seed": args.seed,
        "epochs": args.epochs,
        "lr": args.lr,
        "lora_r": args.lora_r,
        "batch_size": args.batch_size,
        "device": device,
        "versions": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "peft": peft_module.__version__,
        },
        "dataset": {
            "path": args.sft,
            "sha256": _sha256_file(sft_path),
            "rows_by_split": {k: len(v) for k, v in sorted(by_split.items())},
        },
        "losses": losses,
        "zero_shot_base": base_metrics,
        "lexical_baseline": lexical_metrics,
        "lora": tuned_metrics,
        "gate": {
            "criterion": "lora test accuracy > lexical baseline test accuracy",
            "lexical_test_accuracy": lexical_metrics["test"]["accuracy"],
            "lora_test_accuracy": tuned_metrics["test"]["accuracy"],
            "passed": gate_passes(lexical_metrics["test"], tuned_metrics["test"]["accuracy"]),
        },
        "test_predictions": tuned_rows["test"],
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--sft", default=SFT_PATH)
    parser.add_argument("--out-dir", default=MODEL_OUT)
    parser.add_argument("--results-out", default=RESULTS_PATH)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--lora-r", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--max-len", type=int, default=512)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--eval-base", action="store_true", help="also eval the zero-shot base model (slow on CPU)")
    parser.add_argument("--gradient-checkpointing", action="store_true", help="trade speed for activation memory")
    args = parser.parse_args(list(argv) if argv is not None else None)

    report = train(args)
    out = REPO_ROOT / args.results_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    base_accuracy = (report["zero_shot_base"].get("test") or {}).get("accuracy")
    print(
        f"test accuracy: lexical={report['lexical_baseline']['test']['accuracy']} "
        f"zero-shot={base_accuracy} "
        f"lora={report['lora']['test']['accuracy']} gate_passed={report['gate']['passed']}"
    )
    print(f"wrote {out}; adapter at {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
