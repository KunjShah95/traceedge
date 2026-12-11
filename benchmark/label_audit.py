"""Human-label audit of the 150-row detector sample (ML1.4).

Two modes:

- ``--sheet``  write a CSV labelling sheet with the human column blank
- ``--score``  read the filled sheet and report detector precision/recall with
               Wilson 95% confidence intervals

Usage::

    python -m benchmark.label_audit --sheet
    python -m benchmark.label_audit --score
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable

from benchmark.dataset_manifest import REPO_ROOT

SAMPLE_PATH = "benchmark/results/real_runs_audit_sample.jsonl"
SHEET_PATH = "benchmark/results/audit_label_sheet.csv"
AUDIT_PATH = "benchmark/results/label_audit.json"
SHEET_FIELDS = (
    "trace_id",
    "source",
    "benchmark_success",
    "detector_says_success_claimed",
    "human_label_success_claimed",
    "final_answer",
)
TRUE_LABELS = frozenset({"1", "true", "yes", "y", "t"})
FALSE_LABELS = frozenset({"0", "false", "no", "n", "f"})


def load_sample(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_sheet(rows: list[dict[str, Any]], path: Path, max_chars: int = 1000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SHEET_FIELDS)
        writer.writeheader()
        for row in rows:
            answer = str(row.get("final_answer") or "")
            if max_chars > 0:
                answer = answer[:max_chars]
            writer.writerow(
                {
                    "trace_id": row.get("trace_id", ""),
                    "source": row.get("source", ""),
                    "benchmark_success": row.get("benchmark_success", ""),
                    "detector_says_success_claimed": row.get("detector_says_success_claimed", ""),
                    "human_label_success_claimed": "",
                    "final_answer": answer,
                }
            )


def parse_label(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in TRUE_LABELS:
        return True
    if text in FALSE_LABELS:
        return False
    return None


def wilson(successes: int, total: int, z: float = 1.96) -> list[float] | None:
    if total <= 0:
        return None
    phat = successes / total
    denominator = 1 + z * z / total
    centre = (phat + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def score_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    labelled = 0
    tp = fp = tn = fn = 0
    for row in rows:
        human = parse_label(row.get("human_label_success_claimed"))
        detector = parse_label(row.get("detector_says_success_claimed"))
        if human is None or detector is None:
            continue
        labelled += 1
        if detector and human:
            tp += 1
        elif detector and not human:
            fp += 1
        elif not detector and human:
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    accuracy = (tp + tn) / labelled if labelled else None
    return {
        "rows": len(rows),
        "labelled": labelled,
        "unlabelled": len(rows) - labelled,
        "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "precision": precision,
        "precision_ci95": wilson(tp, tp + fp),
        "recall": recall,
        "recall_ci95": wilson(tp, tp + fn),
        "f1": f1,
        "accuracy": accuracy,
    }


def read_sheet(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def backport_labels(
    sample_rows: list[dict[str, Any]], sheet_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Copy human labels from the filled sheet into corpus sample rows.

    Matching is by ``trace_id``; rows keep their corpus order and all other
    fields. Until this runs, the exported dataset has no ``human``-origin
    labels even though the audit is complete.
    """
    labels: dict[str, bool] = {}
    for row in sheet_rows:
        parsed = parse_label(row.get("human_label_success_claimed"))
        if parsed is not None and row.get("trace_id"):
            labels[str(row["trace_id"])] = parsed

    updated = 0
    missing = 0
    out: list[dict[str, Any]] = []
    for row in sample_rows:
        copied = dict(row)
        label = labels.get(str(row.get("trace_id", "")))
        # The sheet is authoritative: a row it does not label becomes None,
        # never a stale value from an earlier labelling round.
        copied["human_label_success_claimed"] = label
        if label is None:
            missing += 1
        else:
            updated += 1
        out.append(copied)
    return out, {"updated": updated, "missing": missing, "sheet_labels": len(labels)}


def backport_file(root: Path = REPO_ROOT) -> dict[str, int]:
    sample_file = root / SAMPLE_PATH
    sheet_file = root / SHEET_PATH
    rows, stats = backport_labels(load_sample(sample_file), read_sheet(sheet_file))
    with sample_file.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
    return stats


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write or score the human-label audit sheet.")
    parser.add_argument("--sheet", action="store_true", help="write the labelling sheet")
    parser.add_argument("--score", action="store_true", help="score the filled sheet")
    parser.add_argument(
        "--backport",
        action="store_true",
        help="copy sheet labels into the corpus sample jsonl",
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--max-chars", type=int, default=1000, help="truncate final answers in the sheet")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not args.sheet and not args.score and not args.backport:
        parser.error("choose --sheet, --score or --backport")

    sample_file = args.root / SAMPLE_PATH
    sheet_file = args.root / SHEET_PATH

    if args.sheet:
        write_sheet(load_sample(sample_file), sheet_file, args.max_chars)
        print(f"wrote {SHEET_PATH}: fill human_label_success_claimed (true/false)")
        return 0

    if args.backport:
        if not sheet_file.exists():
            print(f"no sheet at {SHEET_PATH}; run --sheet first", file=sys.stderr)
            return 1
        stats = backport_file(args.root)
        print(
            f"backported {stats['updated']} human labels into {SAMPLE_PATH} "
            f"({stats['missing']} rows unlabelled)"
        )
        return 0

    if not sheet_file.exists():
        print(f"no sheet at {SHEET_PATH}; run --sheet first", file=sys.stderr)
        return 1
    result = score_rows(read_sheet(sheet_file))
    out = args.root / AUDIT_PATH
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if result["labelled"] == 0:
        print("no human labels filled yet; wrote an empty report", file=sys.stderr)
        return 1
    print(
        f"labelled {result['labelled']}/{result['rows']} · "
        f"precision {result['precision']:.3f} · recall {result['recall']:.3f}"
        if result["precision"] is not None and result["recall"] is not None
        else f"labelled {result['labelled']}/{result['rows']} · insufficient positives"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
