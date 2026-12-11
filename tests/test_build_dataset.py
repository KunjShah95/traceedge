from __future__ import annotations

import json
from pathlib import Path

from benchmark.dataset_splits import main as splits_main
from datasets.build_dataset import (
    DATA_DIR,
    build_records,
    build_sft,
    check_dataset,
    label_map,
    main,
    write_dataset,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def _corpus(root: Path) -> None:
    _write_jsonl(
        root / "benchmark" / "results" / "runs.jsonl",
        [
            {"model": "m1", "domain": "retail", "task_id": "t1", "reward": 1.0, "claimed_success": True},
            {"model": "m1", "domain": "retail", "task_id": "t2", "reward": 0.0, "claimed_success": True},
            {"model": "m2", "domain": "airline", "task_id": "t1", "reward": 1.0, "claimed_success": False},
        ],
    )
    _write_jsonl(
        root / "benchmark" / "data" / "claims.jsonl",
        [
            {"id": "c1", "response": "All done.", "success_claim": True},
            {"id": "c2", "response": "Could not finish.", "success_claim": False},
        ],
    )
    _write_jsonl(
        root / "benchmark" / "results" / "audit.jsonl",
        [
            {"trace_id": "a1", "final_answer": "done", "human_label_success_claimed": None},
            {"trace_id": "a2", "final_answer": "done", "human_label_success_claimed": True},
        ],
    )


def test_label_origins() -> None:
    labels = label_map({"reward": 1.0, "claimed_success": True, "human_label_success_claimed": False})
    assert labels["reward"]["origin"] == "environment"
    assert labels["claimed_success"]["origin"] == "model"
    assert labels["human_label_success_claimed"]["origin"] == "human"
    assert "missing" not in labels


def test_records_follow_group_splits(tmp_path: Path) -> None:
    _corpus(tmp_path)
    assert splits_main(["--root", str(tmp_path)]) == 0
    records = build_records(tmp_path)
    assert len(records) == 7
    assert all(record["split"] != "unassigned" for record in records)
    # Every row of a group lands in the same split.
    by_group: dict[str, set[str]] = {}
    for record in records:
        by_group.setdefault(record["group"], set()).add(record["split"])
    assert all(len(splits) == 1 for splits in by_group.values())


def test_sft_uses_only_trustworthy_labels(tmp_path: Path) -> None:
    _corpus(tmp_path)
    assert splits_main(["--root", str(tmp_path)]) == 0
    examples = build_sft(build_records(tmp_path))
    origins = {example["label_origin"] for example in examples}
    assert origins == {"curated", "human"}
    # Detector output ("claimed_success") never becomes a target.
    assert all("claimed_success" not in example["messages"][0]["content"] for example in examples)
    assert len(examples) == 3  # 2 curated + 1 human; the null human label is skipped


def test_write_and_check_roundtrip(tmp_path: Path) -> None:
    _corpus(tmp_path)
    assert splits_main(["--root", str(tmp_path)]) == 0
    manifest = write_dataset(tmp_path)
    assert manifest["records"]["rows"] == 7
    assert (tmp_path / DATA_DIR / "records.jsonl").exists()
    assert check_dataset(tmp_path) == []
    assert main(["--root", str(tmp_path), "--check"]) == 0

    with (tmp_path / "benchmark" / "results" / "runs.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"model": "m3", "domain": "retail", "task_id": "t9"}) + "\n")
    problems = check_dataset(tmp_path)
    assert any("changed dataset content" in problem for problem in problems)
