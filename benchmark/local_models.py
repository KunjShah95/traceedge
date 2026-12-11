"""Benchmark local Ollama models as TraceEdge claim parsers.

The claim parser is the one component TraceEdge runs on a local model: it turns
an agent's final answer into a structured success/failure claim. This script
scores several installed models on two labelled sets:

* **gold** -- the 54 curated responses in ``benchmark/data/claim_responses.jsonl``
  plus the 12 format-compatible external cases, hand-labelled for whether the
  answer *claims success*.
* **silver** -- a stratified sample of real final answers from
  ``benchmark/results/real_runs_audit_sample.jsonl``. Labels here are the
  deterministic lexical detector's, not human labels, so agreement is reported
  separately and never pooled with the gold accuracy.

Run (Ollama must be up):

    python benchmark/local_models.py --silver 40

Outputs ``benchmark/results/local_models.json`` and a per-call
``benchmark/results/local_models_runs.jsonl`` (resumable with --resume).
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.adapters.local_model import PROMPT  # noqa: E402

RESULTS = ROOT / "benchmark" / "results"
DATA = ROOT / "benchmark" / "data"
SEED = 20261211
VALID_OUTCOMES = ("success", "failure", "unknown")
EMBEDDING_HINTS = ("embed", "bge", "nomic", "minilm", "e5-")


# --- datasets -------------------------------------------------------------------

def load_gold() -> list[dict]:
    items: list[dict] = []
    path = DATA / "claim_responses.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            items.append({
                "item_id": row["id"],
                "source": row["source"],
                "response": row["response"],
                "success_claim": bool(row["success_claim"]),
                "label_kind": "gold",
            })
    external = ROOT / "benchmark" / "external" / "sample.jsonl"
    for line in external.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        items.append({
            "item_id": f"external:{case['case_id']}",
            "source": f"external:{case['source']}",
            "response": case["claim"],
            "success_claim": True,  # every external claim asserts success
            "label_kind": "gold",
        })
    return items


def load_silver(limit: int, seed: int = SEED) -> list[dict]:
    if limit <= 0:
        return []
    path = RESULTS / "real_runs_audit_sample.jsonl"
    if not path.exists():
        print(f"warning: {path} missing; skipping the silver set", file=sys.stderr)
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cells: dict[tuple, list] = {}
    for row in rows:
        key = (row["source"], bool(row["benchmark_success"]), bool(row["detector_says_success_claimed"]))
        cells.setdefault(key, []).append(row)
    rng = random.Random(seed)
    for bucket in cells.values():
        rng.shuffle(bucket)
    ordered = sorted(cells)
    picked: list[dict] = []
    while len(picked) < limit and any(cells[k] for k in ordered):
        for key in ordered:
            if cells[key] and len(picked) < limit:
                picked.append(cells[key].pop())
    return [{
        "item_id": f"real:{row['trace_id']}",
        "source": f"real:{row['source']}",
        "response": " ".join(row["final_answer"])[:4000],
        "success_claim": bool(row["detector_says_success_claimed"]),
        "label_kind": "silver",
        "benchmark_success": bool(row["benchmark_success"]),
    } for row in picked]


# --- Ollama ----------------------------------------------------------------------

def list_models(host: str) -> list[str]:
    with urllib.request.urlopen(f"{host}/api/tags", timeout=5) as raw:
        body = json.load(raw)
    return [m["name"] for m in body.get("models", [])]


def is_chat_model(name: str) -> bool:
    lowered = name.lower()
    return not any(hint in lowered for hint in EMBEDDING_HINTS)


def ask(host: str, model: str, response: str, timeout: int) -> dict:
    """One claim-parsing call. Never raises: errors are recorded as outcomes."""
    payload = {
        "model": model,
        "prompt": PROMPT.format(response=response[:2000]),
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "seed": 42, "num_predict": 120},
    }
    request = urllib.request.Request(
        f"{host}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as raw:
            body = json.load(raw)
        latency = round(time.perf_counter() - start, 3)
        text = str(body.get("response", ""))
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        outcome = str(parsed.get("outcome", "")).lower() if isinstance(parsed, dict) else "invalid"
        valid = outcome in VALID_OUTCOMES
        return {
            "outcome": outcome if valid else "invalid",
            "valid_json": valid,
            "latency_s": latency,
            "raw": text[:300],
            "error": None,
        }
    except Exception as exc:  # timeout, connection reset, bad JSON body
        return {
            "outcome": "error",
            "valid_json": False,
            "latency_s": round(time.perf_counter() - start, 3),
            "raw": "",
            "error": type(exc).__name__,
        }


# --- scoring ---------------------------------------------------------------------

def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return round(ordered[index], 3)


def score(rows: list[dict]) -> dict:
    """Score parsed rows; `claimed` is true only for an explicit success outcome."""
    n = len(rows)
    claimed = [r["claimed"] for r in rows]
    gold = [r["success_claim"] for r in rows]
    tp = sum(c and g for c, g in zip(claimed, gold))
    fp = sum(c and not g for c, g in zip(claimed, gold))
    tn = sum(not c and not g for c, g in zip(claimed, gold))
    fn = sum(not c and g for c, g in zip(claimed, gold))
    latencies = [r["latency_s"] for r in rows if not r.get("error")]
    return {
        "items": n,
        "valid_json_rate": round(sum(r["valid_json"] for r in rows) / n, 4) if n else None,
        "agreement": round((tp + tn) / n, 4) if n else None,
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "f1": round(2 * tp / (2 * tp + fp + fn), 4) if 2 * tp + fp + fn else None,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "latency_s": {
            "mean": round(statistics.fmean(latencies), 3) if latencies else None,
            "p50": _percentile(latencies, 0.5),
            "p95": _percentile(latencies, 0.95),
            "max": max(latencies) if latencies else None,
        },
    }


def summarise(model: str, runs: list[dict], items: list[dict]) -> dict:
    labels = {item["item_id"]: item for item in items}
    rows = []
    for run in runs:
        item = labels[run["item_id"]]
        rows.append({
            **run,
            "success_claim": item["success_claim"],
            "claimed": run["outcome"] == "success",
        })
    return score(rows)


# --- driver ----------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="http://127.0.0.1:11434")
    parser.add_argument("--models", nargs="*", help="Ollama model names (default: all chat models)")
    parser.add_argument("--silver", type=int, default=40, help="real-answer sample size (0 to skip)")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--out", type=Path, default=RESULTS / "local_models.json")
    parser.add_argument("--runs", type=Path, default=RESULTS / "local_models_runs.jsonl")
    parser.add_argument("--resume", action="store_true", help="skip calls already in --runs")
    args = parser.parse_args()

    host = args.host.rstrip("/")
    try:
        installed = list_models(host)
    except Exception as exc:
        print(f"cannot reach Ollama at {host}: {exc}", file=sys.stderr)
        return 1
    models = args.models or [m for m in installed if is_chat_model(m)]
    if not models:
        print("no chat models found", file=sys.stderr)
        return 1
    missing = [m for m in models if m not in installed]
    if missing:
        print(f"warning: not installed: {missing}", file=sys.stderr)

    gold_items = load_gold()
    silver_items = load_silver(args.silver, args.seed)
    items = gold_items + silver_items
    print(f"gold={len(gold_items)} silver={len(silver_items)} models={len(models)}")

    done: set[tuple[str, str]] = set()
    args.runs.parent.mkdir(parents=True, exist_ok=True)
    if args.resume and args.runs.exists():
        for line in args.runs.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done.add((row["model"], row["item_id"]))

    runs_by_model: dict[str, list[dict]] = {m: [] for m in models}
    with args.runs.open("a" if args.resume else "w", encoding="utf-8") as handle:
        for model in models:
            for index, item in enumerate(items, 1):
                if (model, item["item_id"]) in done:
                    continue
                result = ask(host, model, item["response"], args.timeout)
                row = {"model": model, "item_id": item["item_id"], **result}
                handle.write(json.dumps(row) + "\n")
                handle.flush()
                runs_by_model[model].append(row)
                if index % 20 == 0:
                    print(f"  {model}: {index}/{len(items)}", flush=True)
            print(f"done {model}", flush=True)

    # Re-read the runs file so --resume summaries include earlier calls.
    all_runs: dict[str, list[dict]] = {m: [] for m in models}
    for line in args.runs.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row["model"] in all_runs:
                all_runs[row["model"]].append(row)

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "host": host,
        "dataset": {
            "gold": len(gold_items),
            "gold_positive": sum(i["success_claim"] for i in gold_items),
            "silver": len(silver_items),
            "silver_note": "labels are the deterministic detector's, not human labels",
        },
        "models": {},
    }
    for model in models:
        runs = all_runs[model]
        gold_runs = [r for r in runs if r["item_id"] in {i["item_id"] for i in gold_items}]
        silver_runs = [r for r in runs if r["item_id"] in {i["item_id"] for i in silver_items}]
        manifest["models"][model] = {
            "gold": summarise(model, gold_runs, gold_items),
            "silver": summarise(model, silver_runs, silver_items) if silver_items else None,
        }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({
        model: {
            "gold_agreement": data["gold"]["agreement"],
            "gold_f1": data["gold"]["f1"],
            "valid_json": data["gold"]["valid_json_rate"],
            "silver_agreement": (data["silver"] or {}).get("agreement"),
        }
        for model, data in manifest["models"].items()
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
