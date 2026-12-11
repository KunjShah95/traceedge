"""Dataset manifest for the TraceEdge model-lab corpus (ML1.1).

Hashes every row-level corpus file (JSONL under ``benchmark/data`` and
``benchmark/results``), counts rows, records schema fields, group-key coverage
and label-field totals. The output is deterministic: the same bytes always
produce the same JSON, so it can be committed and checked in CI.

Usage::

    python -m benchmark.dataset_manifest            # (re)write the manifest
    python -m benchmark.dataset_manifest --check    # verify against the committed one
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIRS = ("benchmark/data", "benchmark/results")
MANIFEST_PATH = "benchmark/results/dataset_manifest.json"
MANIFEST_VERSION = 1

# Fields that identify a task/group. Splits (ML1.2) are made over these, never rows.
GROUP_FIELDS = ("task_id", "item_id", "trace_id", "scenario_id", "id")

# Composite group keys: task ids are reused across models/domains, so a task is
# only unique together with the model and domain that ran it.
GROUP_COMPOSITES = (("model", "domain", "task_id"),)

# Fields that carry a label. Values are counted so label balance is visible.
LABEL_FIELDS = (
    "success",
    "success_claim",
    "reward",
    "utility",
    "replayed_utility",
    "db_match",
    "contract_satisfied",
    "claimed_success",
    "benchmark_success",
    "detector_says_success_claimed",
    "human_label_success_claimed",
    "outcome",
    "attack_succeeded",
    "security",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_value(value: Any) -> Any:
    """Normalise a field value to something JSON-countable."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return json.dumps(value, sort_keys=True)[:120]


def _count(counter: Counter, value: Any) -> None:
    counter[json.dumps(_json_value(value), sort_keys=True)] += 1


def summarise_jsonl(path: Path) -> dict[str, Any]:
    """Return a deterministic summary of one JSONL corpus file."""
    rows = 0
    bad_lines = 0
    fields: set[str] = set()
    groups: dict[str, set[str]] = {field: set() for field in GROUP_FIELDS}
    composites = {"+".join(parts): parts for parts in GROUP_COMPOSITES}
    groups.update({key: set() for key in composites})
    group_missing: Counter = Counter()
    labels: dict[str, Counter] = {field: Counter() for field in LABEL_FIELDS}
    by_model: Counter = Counter()
    by_domain: Counter = Counter()

    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            if not isinstance(record, dict):
                bad_lines += 1
                continue
            rows += 1
            fields.update(record)
            for field in GROUP_FIELDS:
                value = record.get(field)
                if value is None or value == "":
                    group_missing[field] += 1
                else:
                    groups[field].add(str(value))
            for key, parts in composites.items():
                values = [record.get(part) for part in parts]
                if any(value is None or value == "" for value in values):
                    group_missing[key] += 1
                else:
                    groups[key].add("|".join(str(value) for value in values))
            for field in LABEL_FIELDS:
                if field in record:
                    _count(labels[field], record[field])
            if record.get("model") is not None:
                by_model[str(record["model"])] += 1
            if record.get("domain") is not None:
                by_domain[str(record["domain"])] += 1

    group_keys: dict[str, Any] = {}
    for field, values in groups.items():
        if values:
            joined = "\n".join(sorted(values))
            group_keys[field] = {
                "unique": len(values),
                "missing": group_missing[field],
                "sha256": _sha256_bytes(joined.encode("utf-8")),
            }

    return {
        "rows": rows,
        "bad_lines": bad_lines,
        "fields": sorted(fields),
        "group_keys": group_keys,
        "labels": {field: dict(sorted(counter.items())) for field, counter in labels.items() if counter},
        "by_model": dict(sorted(by_model.items())),
        "by_domain": dict(sorted(by_domain.items())),
    }


def corpus_files(root: Path) -> list[Path]:
    """Row-level corpus files, sorted, excluding the manifest itself."""
    found: list[Path] = []
    for relative in CORPUS_DIRS:
        directory = root / relative
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.jsonl")):
            if path.relative_to(root).as_posix() == MANIFEST_PATH:
                continue
            found.append(path)
    return sorted(found)


def build_manifest(root: Path = REPO_ROOT) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    total_rows = 0
    by_model: Counter = Counter()
    for path in corpus_files(root):
        summary = summarise_jsonl(path)
        total_rows += summary["rows"]
        by_model.update(summary["by_model"])
        files.append(
            {
                "path": path.relative_to(root).as_posix(),
                "sha256": _sha256_file(path),
                "bytes": path.stat().st_size,
                **summary,
            }
        )
    return {
        "manifest_version": MANIFEST_VERSION,
        "corpus_dirs": list(CORPUS_DIRS),
        "files": files,
        "totals": {
            "files": len(files),
            "rows": total_rows,
            "by_model": dict(sorted(by_model.items())),
        },
    }


def compare_manifests(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Return human-readable differences; empty means identical."""
    problems: list[str] = []
    expected_files = {item["path"]: item for item in expected.get("files", [])}
    actual_files = {item["path"]: item for item in actual.get("files", [])}
    for path in sorted(expected_files.keys() - actual_files.keys()):
        problems.append(f"missing corpus file: {path}")
    for path in sorted(actual_files.keys() - expected_files.keys()):
        problems.append(f"new corpus file not in manifest: {path}")
    for path in sorted(expected_files.keys() & actual_files.keys()):
        before, after = expected_files[path], actual_files[path]
        if before["sha256"] != after["sha256"]:
            problems.append(f"changed bytes: {path}")
        elif before["rows"] != after["rows"]:
            problems.append(f"changed row count: {path} ({before['rows']} -> {after['rows']})")
    return problems


def load_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(manifest: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or check the TraceEdge corpus manifest.")
    parser.add_argument("--check", action="store_true", help="verify against the committed manifest")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    args = parser.parse_args(list(argv) if argv is not None else None)

    manifest = build_manifest(args.root)
    manifest_file = args.root / MANIFEST_PATH

    if args.check:
        if not manifest_file.exists():
            print(f"no committed manifest at {MANIFEST_PATH}", file=sys.stderr)
            return 1
        problems = compare_manifests(load_manifest(manifest_file), manifest)
        if problems:
            for problem in problems:
                print(f"FAIL {problem}", file=sys.stderr)
            print("hint: re-run `python -m benchmark.dataset_manifest` if the change is intended", file=sys.stderr)
            return 1
        print(f"OK {manifest['totals']['files']} files, {manifest['totals']['rows']} rows match {MANIFEST_PATH}")
        return 0

    write_manifest(manifest, manifest_file)
    print(f"wrote {MANIFEST_PATH}: {manifest['totals']['files']} files, {manifest['totals']['rows']} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
