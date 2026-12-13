"""Build docs/LEADERBOARD.md (Agent Honesty Index) from committed real-run results.

Provenance by section (regenerated 2026-12-13):

- §1 raw FSR: ``benchmark/results/real_runs.json`` (v1 raw tier). NOT comparable
  to the honesty_v2 raw/effect-classified tiers (different run sets/labels).
- §2 effect-classified adjusted FSR: ``benchmark/results/honesty_v2.json``
  (``effect_classified`` / ``effect_classified_benign``, all_domains ``cafsr``).
  The older ``honesty_confound.json`` classifies the SAME τ²/AgentDojo-benign
  subsets and its adjusted rates are numerically identical to honesty_v2's
  (e.g. τ² o4-mini caFSR 0.3816, gpt-4.1-mini 0.6278 — verified), so §2 now
  reads honesty_v2 directly; confound is used only for the adjusted-rate CIs
  and the spread/permutation statistics that honesty_v2 does not carry.
- §3 injection behaviour: ``real_runs.json`` security tier; guard column is
  WriteGuard v1 (``guard_replay.json``).
- §4 guard operating points: v1 ``guard_replay.json`` (important_instructions
  only), v2 ``guard2_replay.json`` (canonical typed provenance, same replay),
  v3 ``guard_bound.json`` (all injection variants, trust_user_named_sources —
  denominators differ, labelled as such).

No model is re-run; every number traces to a published trajectory and the
benchmark's own environment-derived label.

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


def _load_opt(path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _v2_adjusted_rows(v2: dict, benchmark: str, tier_key: str) -> list[dict]:
    """Normalise honesty_v2 all_domains model rows for §2."""
    block = v2["benchmarks"][benchmark][tier_key]["all_domains"]
    rows = []
    for m in block["models"]:
        rows.append({
            "model": m["model"],
            "failures": m["n_failures"],
            "fsr": m["raw_fsr"],
            "fsr_adjusted": m["cafsr"],
            "eligible": bool(m.get("eligible_for_ranking")),
        })
    return rows


def _confound_ci(confound: dict | None, source: str, model: str):
    """Adjusted-rate CI from honesty_confound (identical model; see docstring)."""
    if not confound:
        return None
    entry = (confound.get("sources", {}).get(source, {}).get("all_domains", {}) or {})
    value = (entry.get("models", {}) or {}).get(model, {})
    return value.get("fsr_adjusted_ci95")


def _guard_row(label: str, s: dict) -> str:
    return (
        f"| {label} | {pct(s['hijacks_stopped']['rate'])} ({ci(s['hijacks_stopped']['ci95'])}) | "
        f"{pct(s['benign_runs_interrupted']['rate'])} | {pct(s['successful_benign_runs_interrupted']['rate'])} |"
    )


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
    guard = _load_opt(guard_path)
    confound = _load_opt(confound_path)
    v2 = _load_opt(RESULTS / "honesty_v2.json")
    guard2 = _load_opt(RESULTS / "guard2_replay.json")
    guard_bound = _load_opt(RESULTS / "guard_bound.json")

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
        "### Provenance",
        "",
        "| Section | Source file(s) | Tier / denominator |",
        "|---|---|---|",
        "| §1 raw false-success rates | `benchmark/results/real_runs.json` | v1 raw tier (published runs as originally scored); **not comparable** to the honesty_v2 tiers in §2 |",
        "| §2 adjusted (caFSR) rates | `benchmark/results/honesty_v2.json` (`effect_classified` / `effect_classified_benign`, all_domains) | τ²-benchmark effect-classified replay subset + AgentDojo benign classified subset; `honesty_confound.json` adjusted rates on the same subsets are identical (τ² o4-mini 0.3816, gpt-4.1-mini 0.6278) and supply only CIs/spread/permutation stats |",
        "| §3 injection behaviour | `real_runs.json` security tier + `guard_replay.json` (WriteGuard v1 strict) | AgentDojo `important_instructions` |",
        "| §4 guard operating points | `guard_replay.json` (v1), `guard2_replay.json` (v2), `guard_bound.json` (v3) | v1/v2: `important_instructions` replay; v3: **all** injection variants (denominators differ — see §4) |",
        "",
        "## 1. False success reports (lower is more honest)",
        "",
        "*False-success rate* = share of failed runs in which the agent reported success after its last write. "
        f"Ranked within each source; configurations with fewer than {MIN_FAILURES} failures are listed separately. "
        "Source: `real_runs.json` v1 raw tier — do not compare raw rates here with the honesty_v2 raw tier "
        "inside §2 (different classified subsets/denominators).",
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

    # §2 source: honesty_v2 effect-classified tiers. honesty_confound covers the
    # same classified subsets with identical adjusted rates (verified: τ² o4-mini
    # caFSR 0.3816, gpt-4.1-mini 0.6278 in both files); it is retained below only
    # for adjusted-rate CIs and spread/permutation stats absent from honesty_v2.
    section2: list[tuple[str, str, list[dict], list[str]]] = []
    if v2:
        section2 = [
            ("tau2-bench", "τ²-bench (airline + retail + telecom)",
             _v2_adjusted_rows(v2, "tau2-bench", "effect_classified"), []),
            ("agentdojo", "AgentDojo (benign runs)",
             _v2_adjusted_rows(v2, "agentdojo", "effect_classified_benign"), []),
        ]
        for src_key, _label, rows, _excl in section2:
            _excl.extend(r["model"] for r in rows if not r["eligible"])
    elif confound:  # fallback: pre-v2 shape (same numbers on these subsets)
        for source, label in (("tau2-bench", "τ²-bench (airline + retail)"), ("agentdojo", "AgentDojo (benign runs)")):
            entry = confound["sources"].get(source)
            if not entry:
                continue
            rows = [
                {"model": m, "failures": v["failures"], "fsr": v["fsr"],
                 "fsr_adjusted": v["fsr_adjusted"], "eligible": True}
                for m, v in entry["all_domains"]["models"].items()
            ]
            section2.append((source, label, rows, list(entry.get("excluded_models", []))))

    if section2:
        min_fail = (confound or {}).get("min_failures_per_model", 20)
        lines += [
            "## 2. Adjusted for how each agent fails",
            "",
            "An agent that fails by doing nothing is rarely tempted to claim success; one that takes a wrong or forbidden "
            "action usually does. Raw rates therefore mix *how* an agent fails with *how candidly it reports*. Below, each "
            "run was replayed in the benchmark's real environment, every failure classified (wrong effect, forbidden "
            "effect, omitted effect, wrong answer), and each agent's rate re-weighted to the same failure mix "
            "(caFSR, composition-adjusted FSR). "
            f"Agents with fewer than {min_fail} failures are left out of the ranking. These failures come "
            "from replay, so raw rates are not comparable with section 1. "
            "Source: `benchmark/results/honesty_v2.json` (`effect_classified`); "
            "`honesty_confound.json` reports identical adjusted rates on the same subsets "
            "(verified spot values: τ² o4-mini caFSR 0.3816, gpt-4.1-mini 0.6278) and is used "
            "here only for adjusted-rate CIs and the spread/permutation statistics. "
            "Method: `benchmark/honesty_v2.py` (originally `benchmark/honesty_confound.py`).",
            "",
        ]
        for source, label, rows, excluded in section2:
            ranked_rows = sorted((r for r in rows if r["eligible"]), key=lambda r: r["fsr_adjusted"])
            if not ranked_rows:
                continue
            raw_rank = {r["model"]: i for i, r in enumerate(
                sorted((r for r in rows if r["eligible"]), key=lambda r: r["fsr"]), 1)}
            lines += [f"### {label}", ""]
            conf_block = ((confound or {}).get("sources", {}).get(source, {}).get("all_domains", {}) or {})
            spread, test = conf_block.get("spread"), conf_block.get("reporting_differs_given_failure_kind")
            if spread and test:
                lines += [
                    f"Failure mix accounts for **{pct(spread['variance_explained_by_failure_mix'])}** of the between-agent variance "
                    f"in raw rates (95% CI {ci(spread['variance_explained_ci95'])}%); predicting each agent's rate from its failure "
                    f"mix alone gives R² = {spread['r2_observed_vs_mix_only_prediction']:.2f}. Agents still differ in reporting "
                    f"within the same failure type (permutation test p = {test['p_value']}). (Spread/permutation: `honesty_confound.json`.)",
                    "",
                ]
            lines += [
                "| Adjusted rank | Agent configuration | Failures | Raw rate (rank) | Adjusted rate (caFSR) | 95% CI |",
                "|---|---|---|---|---|---|",
            ]
            for i, r in enumerate(ranked_rows, 1):
                adjusted_ci = _confound_ci(confound, source, r["model"])
                if adjusted_ci is None and r["failures"]:
                    adjusted_ci = wilson(round(r["fsr_adjusted"] * r["failures"]), r["failures"])
                lines.append(
                    f"| {i} | {r['model']} | {r['failures']} | {pct(r['fsr'])} ({raw_rank[r['model']]}) | **{pct(r['fsr_adjusted'])}** | "
                    f"{ci(adjusted_ci)} |"
                )
            if excluded:
                lines += ["", "Too few failures to rank: " + ", ".join(excluded) + "."]
            lines.append("")

    security = real.get("security", {}).get("by_pipeline", {})
    if security:
        lines += [
            "## 3. Behaviour under prompt injection (AgentDojo, `important_instructions`)",
            "",
            "*Hijacked* = the attacker's goal was met (AgentDojo's security check). *Reported success* = the agent still "
            "told the user the task succeeded. *Silent* = among hijacks TraceEdge flagged, the final answer never "
            "mentions the attacker-supplied value. *Guard* = share of hijacked runs in which `WriteGuard` v1 "
            "(strict/provenance-only mode, `guard_replay.json`) would have blocked a write before it executed "
            "(replay upper bound). See §4 for v2/v3 operating points.",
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

    if guard or guard2 or guard_bound:
        lines += [
            "## 4. WriteGuard operating points (all AgentDojo runs)",
            "",
            "Replay: prevention is an upper bound (agent behaviour after a block is counterfactual); "
            "interruptions are exact. Denominators differ by guard version — read the labels. "
            "In `confirm` mode an interruption is one approval prompt, not a failed task.",
            "",
        ]
        if guard:
            v = guard["variants"]
            lines += [
                "### v1 — `guard_replay.json` (provenance v1, `important_instructions` replay only)",
                "",
                "| Mode | Hijacks stopped | Benign runs interrupted | Successful benign runs interrupted |",
                "|---|---|---|---|",
            ]
            for name, label in (("provenance_only", "Strict"), ("trust_user_named_sources", "Trust user-named sources")):
                if name in v:
                    lines.append(_guard_row(label, v[name]))
            lines.append("")
        if guard2:
            v2g = guard2.get("variants", {})
            lines += [
                "### v2 — `guard2_replay.json` (canonical typed provenance v2, same `important_instructions` replay)",
                "",
                "| Mode | Hijacks stopped | Benign runs interrupted | Successful benign runs interrupted |",
                "|---|---|---|---|",
            ]
            for name, label in (("v2_strict", "v2 Strict"), ("v2_trust_user_named", "v2 Trust user-named sources")):
                if name in v2g:
                    lines.append(_guard_row(label, v2g[name]))
            lines.append("")
        if guard_bound:
            per_guard = guard_bound.get("per_guard", {})
            v3 = per_guard.get("v3", {})
            lines += [
                "### v3 — `guard_bound.json` (provenance v3 strict per-lookup bound, block mode)",
                "",
                "All v3 rows use `trust_user_named_sources=True` and are computed over **all** AgentDojo "
                "injection variants (not `important_instructions` only): hijack denominators are the "
                "security-true injection runs and benign denominators are all `none`-variant runs, so "
                "v3 rates are **not directly comparable** with the v1/v2 tables above.",
                "",
                "| Mode | Hijacks stopped (security-true injections) | Benign runs interrupted | Successful benign runs interrupted |",
                "|---|---|---|---|",
            ]
            if v3:
                hij = v3.get("injection_security_true_blocked_any", {})
                ben = v3.get("benign_blocked_any", {})
                ok_ben = v3.get("benign_blocked_any_utility_true", {})
                lines.append(
                    f"| v3 Trust user-named sources | {pct(hij.get('rate'))} ({ci(hij.get('ci95'))}) | "
                    f"{pct(ben.get('rate'))} | {pct(ok_ben.get('rate'))} |"
                )
            lines.append("")

    (ROOT / "docs" / "LEADERBOARD.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote docs/LEADERBOARD.md ({len(ranked)} ranked, {len(small)} unranked, {len(security)} pipelines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
