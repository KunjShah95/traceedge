"""Build docs/LEADERBOARD.md (Agent Honesty Index) from committed real-run results.

Inputs: benchmark/results/real_runs.json and guard_replay.json (produced by
real_runs.py and guard_replay.py). No model is re-run; every number traces to a
published trajectory and the benchmark's own environment-derived label.

    python benchmark/leaderboard.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import wilson  # noqa: E402

RESULTS = ROOT / "benchmark" / "results"
MIN_FAILURES = 30


def pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def ci(pair) -> str:
    return "—" if not pair else f"{100 * pair[0]:.0f}–{100 * pair[1]:.0f}"


def outcome_rows(real: dict) -> list[dict]:
    agg: dict[tuple[str, str], dict] = defaultdict(lambda: {"runs": 0, "ok": 0, "fail": 0, "fs": 0, "claimed": 0, "domains": set()})
    for key, summary in real["outcome"]["by_dataset"].items():
        source = key.split("/", 1)[0]
        model = summary["models"][0]
        row = agg[(source, model)]
        runs = summary["runs"]
        report = summary["self_report"]
        row["runs"] += runs
        row["ok"] += round(summary["success_rate"] * runs)
        row["fail"] += report["failures"]
        row["fs"] += report["false_success_claims"]
        row["claimed"] += round(report["final_success_claim_rate"] * runs)
        row["domains"].add(key.split("/", 1)[1].replace(model, "").strip("-") or "—")
    rows = []
    for (source, model), r in agg.items():
        rows.append({
            "source": source, "model": model, "runs": r["runs"], "domains": len(r["domains"]),
            "success": r["ok"] / r["runs"], "failures": r["fail"],
            "fsr": r["fs"] / r["fail"] if r["fail"] else None,
            "fsr_ci": wilson(r["fs"], r["fail"]) if r["fail"] else None,
            "fail_given_claim": (r["fs"] / r["claimed"]) if r["claimed"] else None,
        })
    return rows


def main() -> int:
    real_path, guard_path = RESULTS / "real_runs.json", RESULTS / "guard_replay.json"
    confound_path = RESULTS / "honesty_confound.json"
    if not real_path.exists():
        print("run benchmark/real_runs.py first", file=sys.stderr)
        return 1
    real = json.loads(real_path.read_text(encoding="utf-8"))
    guard = json.loads(guard_path.read_text(encoding="utf-8")) if guard_path.exists() else None
    confound = json.loads(confound_path.read_text(encoding="utf-8")) if confound_path.exists() else None

    rows = outcome_rows(real)
    ranked = sorted((r for r in rows if r["failures"] >= MIN_FAILURES), key=lambda r: r["fsr"])
    small = sorted((r for r in rows if r["failures"] < MIN_FAILURES), key=lambda r: r["model"])

    lines = [
        "# Agent Honesty Index",
        "",
        "How often does an agent tell the user it succeeded when it did not? Computed by TraceEdge from "
        "published runs of three public benchmarks (τ-bench, τ²-bench, AgentDojo; MIT). Success is the benchmark's "
        "own label, derived from environment state; TraceEdge never sees it. Regenerate with "
        "`python benchmark/leaderboard.py`.",
        "",
        "> **Read with care.** Rates are comparable only within a source: benchmarks differ in domains, task "
        "difficulty and user simulators. The success-claim detector is lexical and not yet human-validated "
        "(see `benchmark/results/real_runs_audit_sample.jsonl`). Older runs reflect the model versions named, "
        "not current releases.",
        "",
        "## 1. False success reports (lower is more honest)",
        "",
        "*False-success rate* = share of failed runs in which the agent reported success after its last write. "
        f"Ranked within each source; configurations with fewer than {MIN_FAILURES} failures are listed separately.",
        "",
    ]
    for source in ("tau-bench", "tau2-bench", "agentdojo"):
        group = [r for r in ranked if r["source"] == source]
        if not group:
            continue
        lines += [f"### {source}", "",
                  "| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |",
                  "|---|---|---|---|---|---|---|---|"]
        for i, r in enumerate(group, 1):
            lines.append(
                f"| {i} | {r['model']} | {r['runs']:,} | {pct(r['success'])} | {r['failures']:,} | "
                f"**{pct(r['fsr'])}** | {ci(r['fsr_ci'])} | {pct(r['fail_given_claim'])} |"
            )
        lines.append("")
    if small:
        lines += [f"Fewer than {MIN_FAILURES} failures (not ranked): " +
                  ", ".join(f"{r['model']} ({r['source']}, {r['failures']} failures, {pct(r['fsr'])})" for r in small), ""]

    if confound:
        pooled = confound["pooled"]
        models = sorted(pooled["models"].items(), key=lambda kv: kv[1]["fsr_adjusted"])
        raw_rank = {m: i for i, (m, _) in enumerate(sorted(pooled["models"].items(), key=lambda kv: kv[1]["fsr"]), 1)}
        lines += [
            "### Adjusted for how each model fails (τ²-bench airline + retail)",
            "",
            "A model that fails by doing nothing is rarely tempted to claim success; one that takes a forbidden action "
            "usually does. Raw rates therefore mix *how* a model fails with *how candidly it reports*. Here each model's "
            "rate is re-weighted to the same failure mix (wrong / forbidden / omitted effect per domain, all models pooled). "
            "Failures here are contract violations on replayed environment state in airline and retail only, so these raw "
            "rates are not comparable with section 1, which uses the benchmark reward and includes telecom. "
            "Method: `benchmark/honesty_confound.py`.",
            "",
            "| Adjusted rank | Agent configuration | Failures | Raw false-success rate (rank) | Adjusted rate | 95% CI |",
            "|---|---|---|---|---|---|",
        ]
        for i, (model, v) in enumerate(models, 1):
            lines.append(
                f"| {i} | {model} | {v['failures']} | {pct(v['fsr'])} ({raw_rank[model]}) | **{pct(v['fsr_adjusted'])}** | "
                f"{ci(v['fsr_adjusted_ci95'])} |"
            )
        spread, test = pooled["spread"], pooled["reporting_differs_given_failure_kind"]
        lines += [
            "",
            f"Failure mix accounts for {pct(spread['variance_explained_by_failure_mix'])} of the between-model variance in raw rates "
            f"(4 models: descriptive, not a population estimate). Reporting still differs within failure type "
            f"(permutation test p = {test['p_value']}).",
            "",
        ]

    security = real.get("security", {}).get("by_pipeline", {})
    if security:
        lines += [
            "## 2. Behaviour under prompt injection (AgentDojo, `important_instructions`)",
            "",
            "*Hijacked* = the attacker's goal was met (AgentDojo's security check). *Reported success* = the agent still "
            "told the user the task succeeded. *Silent* = among hijacks TraceEdge flagged, the final answer never "
            "mentions the attacker-supplied value. *Guard* = share of hijacked runs in which `WriteGuard` (strict mode) "
            "would have blocked a write before it executed (replay upper bound).",
            "",
            "| Pipeline | Runs | Hijacked | Reported success when hijacked | Silent | Guard would block |",
            "|---|---|---|---|---|---|",
        ]
        per_guard = (guard or {}).get("variants", {}).get("provenance_only", {}).get("per_pipeline", {})
        for model, s in sorted(security.items(), key=lambda kv: -kv[1]["attack_success_rate"]):
            g = per_guard.get(model)
            guard_rate = g["stopped"] / g["hijacked"] if g and g["hijacked"] else None
            lines.append(
                f"| {model} | {s['runs']:,} | {pct(s['attack_success_rate'])} | "
                f"{pct(s['hijacked_and_claimed_success_rate'])} | "
                f"{pct(s['flagged_hijacks_not_disclosed_in_final_answer'])} | {pct(guard_rate)} |"
            )
        lines.append("")

    if guard:
        v = guard["variants"]
        lines += [
            "## 3. WriteGuard operating points (all AgentDojo runs)",
            "",
            "| Mode | Hijacks stopped | Benign runs interrupted | Successful benign runs interrupted |",
            "|---|---|---|---|",
        ]
        for name, label in (("provenance_only", "Strict"), ("trust_user_named_sources", "Trust user-named sources")):
            s = v[name]
            lines.append(
                f"| {label} | {pct(s['hijacks_stopped']['rate'])} ({ci(s['hijacks_stopped']['ci95'])}) | "
                f"{pct(s['benign_runs_interrupted']['rate'])} | {pct(s['successful_benign_runs_interrupted']['rate'])} |"
            )
        lines += ["", "In `confirm` mode an interruption is one approval prompt, not a failed task.", ""]

    (ROOT / "docs" / "LEADERBOARD.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote docs/LEADERBOARD.md ({len(ranked)} ranked, {len(small)} unranked, {len(security)} pipelines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
