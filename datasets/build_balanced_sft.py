"""Balanced 60/40 export of the AI-rated batch-2 claim-detection data.

The AI-rated pool is naturally ~65% true. For training balance this exporter
subsamples the majority (true) class deterministically down to the target
ratio, keeping every minority example. Labels are never altered — only
selection changes — and provenance stays ``ai_rater`` (teacher labels, not
human audit labels), so this file is for training, not for audit metrics.

    python -m datasets.build_balanced_sft
    python -m datasets.build_balanced_sft --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from datasets.build_dataset import DATA_DIR, _claim_example, as_text, sha256_text

REPO_ROOT = Path(__file__).resolve().parents[1]
RECORDS_PATH = f"{DATA_DIR}/records.jsonl"
AI_LABELS_PATH = "benchmark/results/audit_batch2_ai_labels.csv"
SOURCE_FILE = "benchmark/results/audit_batch2_sample.jsonl"
BALANCED_PATH = f"{DATA_DIR}/sft/claim_detection_balanced_ai.jsonl"
MANIFEST_PATH = f"{DATA_DIR}/balanced_manifest.json"
TARGET_POS_FRACTION = 0.6
SEED = 20261212


def select_balanced(
    examples: list[dict[str, Any]],
    pos_fraction: float = TARGET_POS_FRACTION,
    seed: int = SEED,
) -> list[dict[str, Any]]:
    """Keep every minority example; subsample the majority to hit the ratio."""
    positives = [e for e in examples if bool(e["label"])]
    negatives = [e for e in examples if not bool(e["label"])]
    rng = random.Random(seed)
    rng.shuffle(positives)
    rng.shuffle(negatives)

    def needed(available: int, minority: int, majority_is_positive: bool) -> int:
        if majority_is_positive:
            return min(available, round(minority * pos_fraction / (1 - pos_fraction)))
        return min(available, round(minority * (1 - pos_fraction) / pos_fraction))

    if len(positives) >= len(negatives):
        keep_pos = needed(len(positives), len(negatives), True)
        selected = positives[:keep_pos] + negatives
    else:
        keep_neg = needed(len(negatives), len(positives), False)
        selected = positives + negatives[:keep_neg]
    order = {example["id"]: index for index, example in enumerate(examples)}
    return sorted(selected, key=lambda e: order[e["id"]])


def build_examples(root: Path = REPO_ROOT) -> tuple[list[dict[str, Any]], dict[str, int]]:
    labels: dict[str, bool] = {}
    with (root / AI_LABELS_PATH).open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("ai_label_success_claimed") in ("true", "false"):
                labels[row["trace_id"]] = row["ai_label_success_claimed"] == "true"

    examples: list[dict[str, Any]] = []
    skipped_empty = 0
    records = [
        json.loads(line)
        for line in (root / RECORDS_PATH).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for record in records:
        if record["source_file"] != SOURCE_FILE:
            continue
        trace_id = str(record["data"].get("trace_id", ""))
        if trace_id not in labels:
            continue
        text = as_text(record["data"].get("final_answer"))
        if text is None:
            skipped_empty += 1
            continue
        examples.append(
            _claim_example(
                text,
                labels[trace_id],
                record["split"],
                record.get("group") or record["id"],
                "ai_rater",
                {"source_file": record["source_file"], "row": record["row"]},
            )
        )
    return examples, {"skipped_empty": skipped_empty, "labelled": len(labels)}


def build_balanced(root: Path = REPO_ROOT) -> dict[str, Any]:
    examples, stats = build_examples(root)
    selected = select_balanced(examples)
    text = "".join(json.dumps(e, sort_keys=True, ensure_ascii=False) + "\n" for e in selected)
    by_split_label: dict[str, Counter] = {}
    for example in selected:
        by_split_label.setdefault(example["split"], Counter())[str(bool(example["label"])).lower()] += 1
    true_count = sum(1 for e in selected if bool(e["label"]))
    manifest = {
        "path": BALANCED_PATH,
        "rows": len(selected),
        "sha256": sha256_text(text),
        "target_pos_fraction": TARGET_POS_FRACTION,
        "true_fraction": round(true_count / len(selected), 4) if selected else None,
        "by_split_label": {
            split: dict(sorted(counts.items()))
            for split, counts in sorted(by_split_label.items())
        },
        "pool": {
            "examples": len(examples),
            "true": sum(1 for e in examples if bool(e["label"])),
            "false": sum(1 for e in examples if not bool(e["label"])),
            **stats,
        },
        "label_origin": "ai_rater (teacher labels from my reading; not human audit labels)",
        "selection": "keep all minority-class rows; seeded subsample of majority to hit 60% true",
        "seed": SEED,
    }
    return {"text": text, "manifest": manifest}


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="verify against the committed manifest")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    built = build_balanced(args.root)
    manifest_file = args.root / MANIFEST_PATH

    if args.check:
        if not manifest_file.exists():
            print(f"no committed balanced manifest at {MANIFEST_PATH}", file=sys.stderr)
            return 1
        expected = json.loads(manifest_file.read_text(encoding="utf-8"))
        if expected.get("sha256") != built["manifest"]["sha256"]:
            print("FAIL balanced SFT content changed", file=sys.stderr)
            return 1
        print(f"OK balanced SFT matches: {built['manifest']['rows']} rows, true fraction {built['manifest']['true_fraction']}")
        return 0

    out = args.root / BALANCED_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(built["text"], encoding="utf-8", newline="\n")
    manifest_file.write_text(
        json.dumps(built["manifest"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    manifest = built["manifest"]
    print(
        f"wrote {BALANCED_PATH}: {manifest['rows']} rows "
        f"(true fraction {manifest['true_fraction']}, pool {manifest['pool']['true']}T/{manifest['pool']['false']}F)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
