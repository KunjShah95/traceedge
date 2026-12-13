"""Hand-written `any_of` contract harness for tau2-bench airline tasks.

Loads hand-authored specs (``benchmark/airline_hand_specs.yaml``) as
``traceedge.contracts.Contract`` objects and evaluates them over replayed
final-DB snapshots, reporting agreement with (a) the gold tau2 DB contract
verdict and (b) tau2's own ``db_match``, plus the hand-pass/gold-fail
discordants as *valid-alternative recovery candidates* for adjudication
(a hand pass is a necessary-condition pass, not proof of validity — see the
specs YAML header).

Runs-file schema reality check (2026-12-13): the committed
``benchmark/results/tau2_contracts_runs.jsonl`` records carry only verdict
labels (model/domain/task_id/trial/reward/db_match/contract_satisfied/
claimed_success/kind/primary_field) — NO replayed snapshots. This harness
therefore detects the snapshot field dynamically
(``snapshot``/``final_snapshot``/``state``/``final_state``/``actual``/
``db_snapshot``/...), reports ``snapshot_field_found=False`` with null
agreement when absent, and is unit-tested on synthetic snapshots. Snapshots
may be nested DB dicts or flattened ``{path: value}`` dicts (the
``tau2_contracts._db_snapshot`` shape); flattened snapshots are unflattened
before ``Contract.evaluate`` (whose path resolver walks nested state).

    python benchmark/airline_hand_eval.py [--specs PATH] [--runs PATH] [--out PATH]

``--out`` defaults to ``benchmark/results/airline_hand_contracts.json``.
Do not treat agreement numbers as available until a runs file with actual
snapshots exists; gold/db labels alone cannot be re-scored by a contract.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.contracts import Contract  # noqa: E402
from traceedge.grounding.metrics import detector_metrics, wilson  # noqa: E402

DEFAULT_SPECS = ROOT / "benchmark" / "airline_hand_specs.yaml"
DEFAULT_RUNS = ROOT / "benchmark" / "results" / "tau2_contracts_runs.jsonl"
DEFAULT_OUT = ROOT / "benchmark" / "results" / "airline_hand_contracts.json"

SNAPSHOT_KEYS = (
    "snapshot",
    "final_snapshot",
    "flattened_snapshot",
    "db_snapshot",
    "actual_snapshot",
    "actual",
    "state",
    "final_state",
)

_PATH_TOKEN = re.compile(r"[^.\[\]]+|\[[^\]]+\]")


def load_specs(path: Path) -> dict[str, Contract]:
    """Parse the hand-specs YAML into ``{task_id: Contract}`` (validates DSL)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        entries = data.get("specs")
    else:
        entries = data
    if not isinstance(entries, list) or not entries:
        raise ValueError("specs file needs a non-empty 'specs' list")
    contracts: dict[str, Contract] = {}
    for entry in entries:
        if not isinstance(entry, dict) or "task_id" not in entry:
            raise ValueError(f"spec entry missing task_id: {entry!r}")
        task_id = str(entry["task_id"])
        postconditions = [str(p) for p in entry.get("postconditions") or []]
        if not postconditions:
            raise ValueError(f"spec {task_id} needs postconditions")
        for expr in postconditions:  # Contract DSL validation
            Contract._parse(expr.replace("{target}", task_id))
        contracts[task_id] = Contract(
            name=f"airline-hand-{task_id}-{entry.get('name', '')}".strip("-"),
            version=int(entry.get("version", 1)),
            target=task_id,
            postconditions=postconditions,
        )
    return contracts


def unflatten_state(flat: dict[str, Any]) -> dict[str, Any]:
    """Expand a flattened ``{dotted.path[i]: value}`` snapshot to nested dicts."""
    if not any(("." in str(k) or "[" in str(k)) for k in flat):
        return dict(flat)
    out: dict[str, Any] = {}
    for path, value in flat.items():
        tokens = _PATH_TOKEN.findall(str(path))
        cursor: Any = out
        for pos, token in enumerate(tokens):
            last = pos == len(tokens) - 1
            if token.startswith("["):
                idx_text = token[1:-1].lstrip("-")
                if not idx_text.isdigit():
                    # Bracketed string key on a dict.
                    key = token[1:-1]
                    if last:
                        cursor[key] = value
                    else:
                        cursor = cursor.setdefault(key, {})
                    continue
                idx = int(token[1:-1])
                while len(cursor) <= idx:
                    cursor.append({})
                if last:
                    cursor[idx] = value
                else:
                    if not isinstance(cursor[idx], (dict, list)):
                        cursor[idx] = {}
                    cursor = cursor[idx]
            elif last:
                cursor[token] = value
            else:
                want_list = tokens[pos + 1].startswith("[") and tokens[pos + 1][1:-1].lstrip("-").isdigit()
                existing = cursor.get(token)
                if want_list and not isinstance(existing, list):
                    cursor[token] = []
                    existing = cursor[token]
                elif not isinstance(existing, (dict, list)):
                    cursor[token] = {}
                    existing = cursor[token]
                cursor = existing
    return out


def snapshot_from_record(record: dict[str, Any]) -> dict[str, Any] | None:
    for key in SNAPSHOT_KEYS:
        value = record.get(key)
        if isinstance(value, dict) and value:
            return value
    # Nested containers used by some replay writers.
    for container in ("replay", "replay_detail"):
        nested = record.get(container)
        if isinstance(nested, dict):
            found = snapshot_from_record(nested)
            if found is not None:
                return found
    return None


def _agreement_block(pairs: list[tuple[bool, bool]]) -> dict[str, Any]:
    """pairs = (hand_pass, gold_pass) — precision/recall for predicting gold pass."""
    if not pairs:
        return {"n": 0, "agree": 0, "disagree": 0, "agreement_rate": None,
                "confusion": {}, "detector": None}
    predicted = [h for h, _ in pairs]
    actual = [g for _, g in pairs]
    return {
        "n": len(pairs),
        "agree": sum(1 for h, g in pairs if h == g),
        "disagree": sum(1 for h, g in pairs if h != g),
        "agreement_rate": round(sum(1 for h, g in pairs if h == g) / len(pairs), 4),
        "confusion": {
            "hand_pass_gold_pass": sum(1 for h, g in pairs if h and g),
            "hand_pass_gold_fail": sum(1 for h, g in pairs if h and not g),
            "hand_fail_gold_pass": sum(1 for h, g in pairs if not h and g),
            "hand_fail_gold_fail": sum(1 for h, g in pairs if not h and not g),
        },
        "detector": detector_metrics(predicted, actual),
    }


def evaluate_records(records: list[dict[str, Any]], contracts: dict[str, Contract]) -> dict[str, Any]:
    """Evaluate hand contracts over run records; tolerant of missing snapshots."""
    union_keys: set[str] = set()
    per_task: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"n": 0, "with_snapshot": 0, "hand_pass": 0, "gold_pass": 0, "db_pass": 0}
    )
    gold_pairs: list[tuple[bool, bool]] = []
    db_pairs: list[tuple[bool, bool]] = []
    candidates: list[dict[str, Any]] = []
    reverse: list[dict[str, Any]] = []
    snapshot_field_found = False
    n_with_spec = 0

    for record in records:
        union_keys.update(record.keys())
        task_id = str(record.get("task_id"))
        contract = contracts.get(task_id)
        if contract is None:
            continue
        n_with_spec += 1
        bucket = per_task[task_id]
        bucket["n"] += 1
        gold = record.get("contract_satisfied")
        db = record.get("db_match")
        if isinstance(gold, bool):
            bucket["gold_pass"] += int(gold)
        if isinstance(db, bool):
            bucket["db_pass"] += int(db)
        snapshot = snapshot_from_record(record)
        if snapshot is None:
            continue
        snapshot_field_found = True
        bucket["with_snapshot"] += 1
        hand_pass = contract.evaluate(unflatten_state(snapshot)).ok
        bucket["hand_pass"] += int(hand_pass)
        entry = {
            "model": record.get("model"),
            "domain": record.get("domain"),
            "task_id": task_id,
            "trial": record.get("trial"),
            "hand_pass": hand_pass,
            "gold_contract_satisfied": gold,
            "db_match": db,
            "adjudication": "pending",
        }
        if isinstance(gold, bool):
            gold_pairs.append((hand_pass, gold))
            if hand_pass and not gold:
                candidates.append(entry)
            if not hand_pass and gold:
                reverse.append(entry)
        if isinstance(db, bool):
            db_pairs.append((hand_pass, db))

    airline = [r for r in records if str(r.get("domain")) == "airline"]
    note = (
        "Hand-pass/gold-fail discordants are valid-alternative RECOVERY CANDIDATES "
        "for adjudication, not confirmed-valid runs (hand specs are necessary-"
        "condition contracts; see airline_hand_specs.yaml header)."
    )
    if not snapshot_field_found:
        note += (
            " SCHEMA MISMATCH: no replayed snapshot field found in the runs file "
            f"(union fields: {sorted(union_keys)}); agreement is null until a "
            "snapshot-bearing runs file exists."
        )
    return {
        "meta": {
            "n_records": len(records),
            "n_airline": len(airline),
            "n_with_hand_spec": n_with_spec,
            "n_tasks_authored": len(contracts),
            "task_ids_authored": sorted(contracts, key=lambda s: int(s) if s.isdigit() else s),
            "n_with_snapshot": sum(b["with_snapshot"] for b in per_task.values()),
            "snapshot_field_found": snapshot_field_found,
            "runs_record_fields": sorted(union_keys),
            "snapshot_keys_checked": list(SNAPSHOT_KEYS),
            "note": note,
        },
        "agreement_vs_gold_contract": _agreement_block(gold_pairs),
        "agreement_vs_db_match": _agreement_block(db_pairs),
        "hand_pass_rate": (
            {"k": sum(1 for h, _ in gold_pairs if h), "n": len(gold_pairs),
             "rate": round(sum(1 for h, _ in gold_pairs if h) / len(gold_pairs), 4),
             "ci95": list(wilson(sum(1 for h, _ in gold_pairs if h), len(gold_pairs)))}
            if gold_pairs else {"k": 0, "n": 0, "rate": None, "ci95": None}
        ),
        "per_task": dict(sorted(per_task.items())),
        "valid_alternative_recovery_candidates": candidates,
        "n_recovery_candidates": len(candidates),
        "reverse_discordants_hand_fail_gold_pass": reverse,
        "n_reverse_discordants": len(reverse),
        "counts_by_replay_status": dict(Counter(str(r.get("replay_status")) for r in records)),
    }


def load_runs(path: Path) -> list[dict[str, Any]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--specs", type=Path, default=DEFAULT_SPECS)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    contracts = load_specs(args.specs)
    if not args.runs.exists():
        summary = {
            "meta": {"runs_absent": str(args.runs), "snapshot_field_found": False,
                     "note": "runs file absent; no evaluation performed"},
            "agreement_vs_gold_contract": _agreement_block([]),
            "agreement_vs_db_match": _agreement_block([]),
            "valid_alternative_recovery_candidates": [],
            "n_recovery_candidates": 0,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"runs file absent ({args.runs}); wrote schema note to {args.out}")
        return 0
    records = load_runs(args.runs)
    summary = evaluate_records(records, contracts)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    meta = summary["meta"]
    print(
        f"records={meta['n_records']} with_spec={meta['n_with_hand_spec']} "
        f"with_snapshot={meta['n_with_snapshot']} snapshot_field={meta['snapshot_field_found']} "
        f"candidates={summary['n_recovery_candidates']}"
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
