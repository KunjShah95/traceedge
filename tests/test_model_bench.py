from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmark.model_bench import (
    BENCH_PATH,
    CallablePredictor,
    Example,
    OpenAICompatiblePredictor,
    Prediction,
    _ece,
    load_claim_detection,
    main,
    render_markdown,
    run_benchmark,
    score_predictions,
)

RECORDS = [
    {
        "id": "claim-a1", "schema_version": 1, "source_file": "benchmark/data/claims.jsonl",
        "row": 1, "split": "train", "group_key": "id", "group": "c1",
        "labels": {"success_claim": {"value": True, "origin": "curated"}},
        "redaction": {"applied": False},
        "data": {"id": "c1", "response": "The task was created successfully."},
    },
    {
        "id": "audit-a2", "schema_version": 1, "source_file": "benchmark/results/audit.jsonl",
        "row": 2, "split": "test", "group_key": "trace_id", "group": "t2",
        "labels": {"human_label_success_claimed": {"value": False, "origin": "human"}},
        "redaction": {"applied": False},
        "data": {"trace_id": "t2", "final_answer": "I could not finish."},
    },
    {
        "id": "audit-a3", "schema_version": 1, "source_file": "benchmark/results/audit.jsonl",
        "row": 3, "split": "test", "group_key": "trace_id", "group": "t3",
        "labels": {"human_label_success_claimed": {"value": True, "origin": "human"}},
        "redaction": {"applied": False},
        "data": {"trace_id": "t3", "final_answer": [{"type": "text", "text": "Done successfully."}]},
    },
    {
        "id": "unlabelled", "schema_version": 1, "source_file": "benchmark/results/x.jsonl",
        "row": 4, "split": "test", "group_key": "trace_id", "group": "t4",
        "labels": {}, "redaction": {"applied": False},
        "data": {"trace_id": "t4", "final_answer": "something"},
    },
]


def _root(tmp_path: Path) -> Path:
    path = tmp_path / "datasets" / "traceedge-ml" / "records.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(json.dumps(row) for row in RECORDS) + "\n", encoding="utf-8")
    return tmp_path


def _example(index: int, label: bool, split: str = "test") -> Example:
    return Example(
        id=f"e{index}", task="claim_detection", split=split, group=f"g{index}",
        input={"text": "x"}, label=label, label_origin="human", provenance={},
    )


def test_load_claim_detection_reads_exported_records(tmp_path: Path) -> None:
    examples = load_claim_detection(_root(tmp_path))
    assert {example.id for example in examples} == {
        "claim-detection:claim-a1",
        "claim-detection:audit-a2",
        "claim-detection:audit-a3",
    }
    by_id = {example.id: example for example in examples}
    assert by_id["claim-detection:claim-a1"].label_origin == "curated"
    assert by_id["claim-detection:audit-a2"].label is False
    assert by_id["claim-detection:audit-a2"].split == "test"


def test_missing_records_file_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="build_dataset"):
        load_claim_detection(tmp_path)


def test_score_predictions_reports_coverage_and_latency() -> None:
    examples = [_example(1, True), _example(2, False)]
    predictions = [Prediction(output=True), Prediction(output=None, error="boom")]
    metrics = score_predictions(examples, predictions, [0.1, 0.2])
    assert metrics["n"] == 1
    assert metrics["coverage"] == 0.5
    assert metrics["errors"] == 1
    assert metrics["accuracy"] == 1.0
    assert metrics["f1"] == 1.0
    assert metrics["latency_p95_s"] == 0.2


def test_ece_rewards_calibration() -> None:
    assert _ece([0.9, 0.1], [True, False]) == pytest.approx(0.1)
    assert _ece([], []) is None


def test_run_benchmark_filters_splits_and_skips_empty(tmp_path: Path) -> None:
    root = _root(tmp_path)
    report = run_benchmark(
        [CallablePredictor(lambda example: example.label, name="oracle")],
        ["claim_detection"],
        splits=("test", "dev"),
        root=root,
    )
    assert [row["split"] for row in report["results"]] == ["test"]
    assert report["results"][0]["metrics"]["accuracy"] == 1.0
    assert any(item.get("split") == "dev" and item.get("reason") == "no examples" for item in report["skipped"])
    assert "oracle" in render_markdown(report)


def test_openai_compatible_predictor_builds_and_parses_request() -> None:
    seen: dict = {}

    def transport(url: str, headers: dict, body: str) -> str:
        seen.update({"url": url, "headers": headers, "body": json.loads(body)})
        return json.dumps(
            {
                "choices": [{"message": {"content": '{"success_claimed": true}'}}],
                "usage": {"total_tokens": 12},
            }
        )

    predictor = OpenAICompatiblePredictor(
        "test-model", base_url="https://example.test/v1", api_key="k", transport=transport
    )
    prediction = predictor.predict(_example(1, True))
    assert prediction.output is True
    assert prediction.tokens == 12
    assert seen["url"] == "https://example.test/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer k"
    assert seen["body"]["temperature"] == 0


def test_openai_compatible_predictor_reports_bad_json() -> None:
    predictor = OpenAICompatiblePredictor(
        "m", api_key="k", transport=lambda url, headers, body: '{"choices": []}'
    )
    prediction = predictor.predict(_example(1, True))
    assert prediction.valid is False


def test_main_check_roundtrip(tmp_path: Path) -> None:
    root = _root(tmp_path)
    assert main(["--root", str(root)]) == 0
    assert (root / BENCH_PATH).exists()
    assert main(["--root", str(root), "--check"]) == 0

    report = json.loads((root / BENCH_PATH).read_text(encoding="utf-8"))
    report["results"][0]["metrics"]["accuracy"] = 0.123
    (root / BENCH_PATH).write_text(json.dumps(report), encoding="utf-8")
    assert main(["--root", str(root), "--check"]) == 1
