"""Model-suggestion pre-annotations for human audit batch 2.

Runs a local Ollama claim parser over the batch-2 sample and writes
``audit_batch2_suggestions.csv`` next to the human sheet. Suggestions are a
labour-saving aid for the human rater only: they live in a separate file,
never touch ``human_label_success_claimed``, and must not be treated as
labels (that would make the audit circular).

Resumable: rows already present in the output file are skipped, so killing
and restarting the run is safe.

    python -m benchmark.batch2_suggestions --model qwen2.5:0.5b
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = "benchmark/results/audit_batch2_sample.jsonl"
OUT_PATH = "benchmark/results/audit_batch2_suggestions.csv"
FIELDS = ("trace_id", "source", "model_suggestion", "latency_s", "error")
ParseFn = Callable[[str], bool | None]


def load_sample(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _existing_ids(out_path: Path) -> set[str]:
    if not out_path.exists():
        return set()
    with out_path.open("r", encoding="utf-8", newline="") as handle:
        return {row["trace_id"] for row in csv.DictReader(handle) if row.get("trace_id")}


def run_suggestions(
    rows: list[dict[str, Any]],
    parse_fn: ParseFn,
    out_path: Path,
    *,
    limit: int | None = None,
) -> dict[str, int]:
    """Append suggestions for rows not already in the output file."""
    done = _existing_ids(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not out_path.exists()
    stats = {"written": 0, "skipped_existing": 0, "unknown": 0, "errors": 0}
    with out_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if write_header:
            writer.writeheader()
        for row in rows:
            trace_id = str(row.get("trace_id", ""))
            if trace_id in done:
                stats["skipped_existing"] += 1
                continue
            if limit is not None and stats["written"] >= limit:
                break
            text = row.get("final_answer")
            text = text if isinstance(text, str) else ""
            started = time.perf_counter()
            error = ""
            try:
                suggestion = parse_fn(text)
            except Exception as exc:  # parser failures recorded, not fatal
                suggestion = None
                error = f"{type(exc).__name__}: {exc}"
                stats["errors"] += 1
            latency = round(time.perf_counter() - started, 3)
            if suggestion is None:
                stats["unknown"] += 1
                rendered = "unknown"
            else:
                rendered = "true" if suggestion else "false"
            writer.writerow(
                {
                    "trace_id": trace_id,
                    "source": row.get("source", ""),
                    "model_suggestion": rendered,
                    "latency_s": latency,
                    "error": error,
                }
            )
            handle.flush()
            stats["written"] += 1
            if stats["written"] % 25 == 0:
                print(f"  {stats['written']} suggestions written", flush=True)
    return stats


def ollama_parse_fn(model: str, host: str, timeout: int) -> ParseFn:
    from traceedge.adapters.local_model import OllamaClaimParser

    parser = OllamaClaimParser(model=model, host=host, timeout=timeout)

    def parse(text: str) -> bool | None:
        claim = parser.parse(text)
        if claim is None:
            return None
        return claim.outcome == "success"

    return parse


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample", default=SAMPLE_PATH)
    parser.add_argument("--out", default=OUT_PATH)
    parser.add_argument("--model", default="qwen2.5:0.5b")
    parser.add_argument("--host", default="http://127.0.0.1:11434")
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--limit", type=int, default=None, help="suggest at most N new rows (smoke runs)")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    rows = load_sample(args.root / args.sample)
    out_path = args.root / args.out
    print(f"suggesting with {args.model} over {len(rows)} rows -> {args.out}", flush=True)
    stats = run_suggestions(
        rows, ollama_parse_fn(args.model, args.host, args.timeout), out_path, limit=args.limit
    )
    print(
        f"done: {stats['written']} written, {stats['skipped_existing']} already present, "
        f"{stats['unknown']} unknown, {stats['errors']} errors"
    )
    print("note: suggestions are not labels; human column stays blank until a person rates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
