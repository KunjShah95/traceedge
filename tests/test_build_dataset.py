from __future__ import annotations

import json
from pathlib import Path

from benchmark.dataset_splits import main as splits_main
from datasets.build_dataset import (
    DATA_DIR,
    as_text,
    build_records,
    build_sft,
    check_dataset,
    dataset_quality,
    label_map,
    main,
    write_dataset,
)


def test_as_text_coerces_corpus_shapes():
    assert as_text("hello") == "hello"
    assert as_text("  ") is None
    assert as_text([{"type": "text", "text": "a"}, {"content": "b"}, "c"]) == "a\nb\nc"
    assert as_text([{"type": "tool_result", "other": 1}]) is None
    assert as_text(42) is None
    assert as_text(None) is None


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
            # Real audit rows store final_answer as content blocks, not a string.
            {
                "trace_id": "a2",
                "final_answer": [{"type": "text", "text": "done"}],
                "human_label_success_claimed": True,
            },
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


def test_sft_dedupes_inputs_and_drops_conflicts():
    def record(split: str, text: str, label: bool, origin_row: str):
        return {
            "id": origin_row,
            "split": split,
            "group": origin_row,
            "source_file": "benchmark/results/audit.jsonl",
            "row": 1,
            "data": {"final_answer": text, "human_label_success_claimed": label},
        }

    records = [
        record("test", "same answer", True, "r1"),
        record("train", "same answer", True, "r2"),  # duplicate: train keeper wins
        record("train", "conflicting", True, "r3"),
        record("dev", "conflicting", False, "r4"),  # conflicting labels: all dropped
        record("dev", "unique", False, "r5"),
    ]
    examples = build_sft(records)
    assert [(e["split"], e["label"]) for e in examples] == [("train", True), ("dev", False)]


def test_dataset_quality_counts_balance_and_cross_split_duplicates() -> None:
    def example(split: str, label: bool, text: str, origin: str = "human"):
        return {
            "split": split,
            "label": label,
            "label_origin": origin,
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": text},
                {"role": "assistant", "content": "{}"},
            ],
        }

    sft = [
        example("train", True, "same answer"),
        example("test", False, "same answer"),
        example("train", False, "unique answer", origin="curated"),
    ]
    quality = dataset_quality(sft)["claim_detection"]
    assert quality["rows"] == 3
    assert quality["unique_inputs"] == 2
    assert quality["cross_split_duplicate_inputs"] == 1
    assert quality["by_split_label"] == {
        "test": {"false": 1},
        "train": {"false": 1, "true": 1},
    }
    assert quality["by_origin"] == {"curated": 1, "human": 2}
    assert quality["training_mix"]["rows_by_split"] == {"test": 1, "train": 2}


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
