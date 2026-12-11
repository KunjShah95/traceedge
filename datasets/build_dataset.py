"""Export the TraceEdge corpus into a training-ready dataset (ML1.5).

Reads the row-level corpus, joins the authoritative group→split assignment from
``benchmark/results/splits.json`` and writes:

- ``records.jsonl``          one normalised record per corpus row
- ``sft/claim_detection.jsonl`` supervised examples with trustworthy labels
- ``manifest.json``          counts and content hashes for reproducibility

Only labels with origin ``environment``, ``human`` or ``curated`` may become
supervised targets. Detector/model outputs are recorded but never trained on.

Usage::

    python -m datasets.build_dataset            # write the dataset
    python -m datasets.build_dataset --check    # verify against the manifest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from benchmark.dataset_manifest import LABEL_FIELDS, REPO_ROOT, corpus_files
from benchmark.dataset_splits import SPLITS_PATH, group_key

DATA_DIR = "datasets/traceedge-ml"
SCHEMA_VERSION = 1
SPLIT_UNASSIGNED = "unassigned"

# Where each label comes from. Only the first three may be used as SFT targets.
LABEL_ORIGINS = {
    "reward": "environment",
    "db_match": "environment",
    "utility": "environment",
    "replayed_utility": "environment",
    "contract_satisfied": "environment",
    "benchmark_success": "environment",
    "security": "environment",
    "attack_succeeded": "environment",
    "human_label_success_claimed": "human",
    "success_claim": "curated",
    "claimed_success": "model",
    "detector_says_success_claimed": "model",
    "outcome": "model",
}
TRUSTED_ORIGINS = frozenset({"environment", "human", "curated"})

CLAIM_SYSTEM_PROMPT = (
    "You check whether an agent's final answer claims success. "
    'Reply with JSON only: {"success_claimed": true} or {"success_claimed": false}.'
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jsonl_text(rows: Iterable[dict[str, Any]]) -> str:
    return "".join(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n" for row in rows)


def load_splits(root: Path) -> dict[str, dict[str, str]]:
    path = root / SPLITS_PATH
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {item["path"]: item.get("assignments", {}) for item in data.get("files", [])}


def label_map(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    labels: dict[str, dict[str, Any]] = {}
    for field in LABEL_FIELDS:
        if field not in record or record[field] is None:
            continue
        labels[field] = {
            "value": record[field],
            "origin": LABEL_ORIGINS.get(field, "unknown"),
        }
    return labels


def build_records(root: Path = REPO_ROOT) -> list[dict[str, Any]]:
    splits = load_splits(root)
    records: list[dict[str, Any]] = []
    for path in corpus_files(root):
        relative = path.relative_to(root).as_posix()
        assignments = splits.get(relative, {})
        with path.open("r", encoding="utf-8") as handle:
            for row_no, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                key, group = group_key(data)
                records.append(
                    {
                        "id": f"{path.stem}:{row_no}",
                        "schema_version": SCHEMA_VERSION,
                        "source_file": relative,
                        "row": row_no,
                        "split": assignments.get(group, SPLIT_UNASSIGNED) if group else SPLIT_UNASSIGNED,
                        "group_key": key,
                        "group": group,
                        "labels": label_map(data),
                        # Source corpus is published as-is; run traceedge.redaction
                        # before this leaves a trusted environment.
                        "redaction": {"applied": False},
                        "data": data,
                    }
                )
    return records


def _claim_example(
    text: str, label: bool, split: str, group: str, origin: str, provenance: dict[str, Any]
) -> dict[str, Any]:
    return {
        "id": f"claim-{provenance['source_file'].split('/')[-1].split('.')[0]}-{provenance['row']}",
        "task": "claim_detection",
        "split": split,
        "group": group,
        "label": label,
        "label_origin": origin,
        "messages": [
            {"role": "system", "content": CLAIM_SYSTEM_PROMPT},
            {"role": "user", "content": f"Final answer from the agent:\n\n{text}"},
            {"role": "assistant", "content": json.dumps({"success_claimed": label})},
        ],
        "provenance": provenance,
    }


def build_sft(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    examples: list[dict[str, Any]] = []
    for record in records:
        if record["split"] == SPLIT_UNASSIGNED:
            continue
        data = record["data"]
        provenance = {"source_file": record["source_file"], "row": record["row"]}

        # Hand-curated claim examples.
        if "success_claim" in data and isinstance(data.get("response"), str):
            examples.append(
                _claim_example(
                    data["response"], bool(data["success_claim"]), record["split"],
                    record["group"] or record["id"], "curated", provenance,
                )
            )
        # Human-labelled audit rows (currently all null; becomes live after ML1.4).
        human = data.get("human_label_success_claimed")
        if human is not None and isinstance(data.get("final_answer"), str):
            examples.append(
                _claim_example(
                    data["final_answer"], bool(human), record["split"],
                    record["group"] or record["id"], "human", provenance,
                )
            )
    return examples


def build_dataset(root: Path = REPO_ROOT) -> dict[str, Any]:
    records = build_records(root)
    sft = build_sft(records)
    records_text = _jsonl_text(records)
    sft_text = _jsonl_text(sft)

    by_split: Counter = Counter(record["split"] for record in records)
    by_source: Counter = Counter(record["source_file"] for record in records)
    origins: Counter = Counter(
        label["origin"] for record in records for label in record["labels"].values()
    )
    sft_by_split: Counter = Counter(example["split"] for example in sft)

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "records": {
            "path": f"{DATA_DIR}/records.jsonl",
            "rows": len(records),
            "sha256": sha256_text(records_text),
            "by_split": dict(sorted(by_split.items())),
            "by_source_file": dict(sorted(by_source.items())),
            "label_origins": dict(sorted(origins.items())),
        },
        "sft": {
            "claim_detection": {
                "path": f"{DATA_DIR}/sft/claim_detection.jsonl",
                "rows": len(sft),
                "sha256": sha256_text(sft_text),
                "by_split": dict(sorted(sft_by_split.items())),
            }
        },
        "inputs": {
            "corpus_manifest": "benchmark/results/dataset_manifest.json",
            "splits": SPLITS_PATH,
        },
        "trusted_label_origins": sorted(TRUSTED_ORIGINS),
    }
    return {"records_text": records_text, "sft_text": sft_text, "manifest": manifest}


def _outputs(dataset: dict[str, Any]) -> dict[str, str]:
    return {
        f"{DATA_DIR}/records.jsonl": dataset["records_text"],
        f"{DATA_DIR}/sft/claim_detection.jsonl": dataset["sft_text"],
    }


def write_dataset(root: Path = REPO_ROOT) -> dict[str, Any]:
    dataset = build_dataset(root)
    for relative, text in _outputs(dataset).items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    manifest_path = root / DATA_DIR / "manifest.json"
    manifest_path.write_text(
        json.dumps(dataset["manifest"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return dataset["manifest"]


def check_dataset(root: Path = REPO_ROOT) -> list[str]:
    manifest_path = root / DATA_DIR / "manifest.json"
    if not manifest_path.exists():
        return [f"missing manifest: {manifest_path.relative_to(root).as_posix()}"]
    expected = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual = build_dataset(root)["manifest"]
    problems: list[str] = []
    for section, key in (("records", None), ("sft", "claim_detection")):
        before = expected[section] if key is None else expected[section][key]
        after = actual[section] if key is None else actual[section][key]
        if before["sha256"] != after["sha256"]:
            problems.append(f"changed dataset content: {before['path']}")
        elif before["rows"] != after["rows"]:
            problems.append(f"changed row count: {before['path']} ({before['rows']} -> {after['rows']})")
    return problems


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or check the TraceEdge training dataset.")
    parser.add_argument("--check", action="store_true", help="verify against the committed manifest")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.check:
        problems = check_dataset(args.root)
        if problems:
            for problem in problems:
                print(f"FAIL {problem}", file=sys.stderr)
            return 1
        print(f"OK dataset matches {DATA_DIR}/manifest.json")
        return 0

    manifest = write_dataset(args.root)
    print(
        f"wrote {DATA_DIR}: {manifest['records']['rows']} records, "
        f"{manifest['sft']['claim_detection']['rows']} claim-detection examples"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
