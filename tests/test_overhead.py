from benchmark.overhead import run


def test_overhead_manifest(tmp_path):
    manifest = run(n=10, output=tmp_path / "overhead.json")
    assert (tmp_path / "overhead.json").exists()
    assert set(manifest["summary"]) == {
        "baseline",
        "trace_only",
        "trace_and_verify",
        "full_pipeline_sqlite",
    }
    for stats in manifest["summary"].values():
        assert stats["n"] == 10
        assert stats["mean_ms"] >= 0
        assert stats["p95_ms"] >= 0
        assert stats["min_ms"] <= stats["median_ms"] <= stats["max_ms"]
    assert manifest["trace_events_per_second"] > 0
    assert all(value >= 0 for value in manifest["overhead_vs_baseline_ms"].values())
