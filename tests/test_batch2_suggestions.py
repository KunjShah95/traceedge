from __future__ import annotations

import csv
from pathlib import Path

from benchmark.batch2_suggestions import run_suggestions


def _rows(ids):
    return [
        {"trace_id": tid, "source": "tau2-bench", "final_answer": f"answer {tid}"}
        for tid in ids
    ]


def test_run_suggestions_writes_and_resumes(tmp_path: Path):
    out = tmp_path / "suggestions.csv"
    parse = lambda text: "answer a" in text  # noqa: E731

    stats = run_suggestions(_rows(["a", "b", "c"]), parse, out, limit=2)
    assert stats["written"] == 2
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert [r["trace_id"] for r in rows] == ["a", "b"]
    assert rows[0]["model_suggestion"] == "true"
    assert rows[1]["model_suggestion"] == "false"

    stats = run_suggestions(_rows(["a", "b", "c"]), parse, out)
    assert stats["written"] == 1
    assert stats["skipped_existing"] == 2
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert [r["trace_id"] for r in rows] == ["a", "b", "c"]


def test_run_suggestions_records_unknown_and_errors(tmp_path: Path):
    out = tmp_path / "suggestions.csv"

    def flaky(text):
        if "boom" in text:
            raise RuntimeError("ollama down")
        return None

    rows = [
        {"trace_id": "x", "source": "tau-bench", "final_answer": "boom"},
        {"trace_id": "y", "source": "tau-bench", "final_answer": "meh"},
    ]
    stats = run_suggestions(rows, flaky, out)
    assert stats["errors"] == 1
    assert stats["unknown"] == 2
    written = list(csv.DictReader(out.open(encoding="utf-8")))
    assert written[0]["model_suggestion"] == "unknown"
    assert "ollama down" in written[0]["error"]
    assert written[1]["error"] == ""
