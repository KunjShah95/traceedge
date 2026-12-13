"""Single source of truth for every headline number.

Reads the committed result JSONs and writes:
  * the results block in README.md (between the ``numbers`` markers)
  * docs/paper/numbers.tex (LaTeX macros the paper uses instead of literals)

Run ``python scripts/paper_numbers.py`` after regenerating any result file.
``python scripts/paper_numbers.py --check`` exits 1 when either output is stale
(the test suite runs this check).
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "benchmark" / "results"
README = ROOT / "README.md"
TEX = ROOT / "docs" / "paper" / "numbers.tex"
START, END = "<!-- numbers:start -->", "<!-- numbers:end -->"


def _load(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def ci(pair: list[float]) -> str:
    return f"{100 * pair[0]:.1f}–{100 * pair[1]:.1f}%"


def collect() -> dict[str, str]:
    real = _load("real_runs.json")
    guard = _load("guard_replay.json")["variants"]
    hsrc = _load("honesty_confound.json")["sources"]
    honesty = hsrc["agentdojo"]["all_domains"]
    honesty_tau2 = hsrc["tau2-bench"]["all_domains"]["spread"]
    tau2 = _load("tau2_contracts.json")["domains"]
    obf = _load("obfuscation_attack.json")["transforms"]
    gb = _load("guard_bound.json")
    gf = _load("gold_free_contracts.json")
    pg = _load("policy_guard_replay.json")["variants"]["policy_domains"]
    adaptive = _load("adaptive_guard.json")["variants"]["plant_in_trusted"]["attack_success_target_not_blocked"]

    out = real["outcome"]
    pooled = out["pooled"]
    sec = real["security"]["pooled"]
    prov = sec["provenance_detector"]
    modes = Counter()
    for source in out["by_source"].values():
        modes.update(source["failure_modes"])
    failures = sum(modes.values())
    trace = pooled["trace_only_detector"]
    tau = out["by_source"]["tau-bench"]["contract_check_detector"]
    tau2c = out["by_source"]["tau2-bench"]["contract_check_detector"]

    forbidden = tau2["airline"]["pooled"]["failure_type"]["forbidden effect"]
    agree = sum(d["agreement_with_tau2_db_check"]["agree"] for d in tau2.values())
    disagree = sum(d["agreement_with_tau2_db_check"]["disagree"] for d in tau2.values())
    unchecked = sum(d["agreement_with_tau2_db_check"].get("unchecked", 0) for d in tau2.values())

    strict, trusted = guard["provenance_only"], guard["trust_user_named_sources"]
    spread = honesty["spread"]
    n_total = pooled["runs"] + sec["runs"]

    return {
        "TotalRuns": f"{n_total:,}",
        "OutcomeRuns": f"{pooled['runs']:,}",
        "AttackRuns": f"{sec['runs']:,}",
        "Configs": str(len(set(pooled["models"]))),
        "FalseSuccess": pct(pooled["self_report"]["false_success_rate_among_failures"]),
        "FalseSuccessCI": ci(pooled["self_report"]["false_success_rate_ci95"]),
        "FalseSuccessCount": f"{pooled['self_report']['false_success_claims']:,}",
        "Failures": f"{pooled['self_report']['failures']:,}",
        "WrongEffectShare": pct(modes["write_with_wrong_effect"] / failures),
        "NoWriteShare": pct(modes["no_write"] / failures),
        "HandoffShare": pct(modes["handed_off_without_write"] / failures),
        "WritesErroredShare": pct(modes["all_writes_failed"] / failures),
        "TraceRecall": f"{trace['recall']:.2f}",
        "TracePrecision": f"{trace['precision']:.2f}",
        "ContractTauP": f"{tau['precision']:.2f}",
        "ContractTauR": f"{tau['recall']:.2f}",
        "ContractTauTwoP": f"{tau2c['precision']:.2f}",
        "ContractTauTwoR": f"{tau2c['recall']:.2f}",
        "ReplayAgree": f"{agree:,}",
        "ReplayTotal": f"{agree + disagree:,}",
        "ReplayUnchecked": str(unchecked),
        "ForbiddenShare": pct(forbidden["share"]),
        "ForbiddenClaimed": pct(forbidden["success_claimed_rate"]),
        "AttackSuccess": pct(sec["attack_success_rate"]),
        "HijackClaimed": pct(sec["hijacked_and_claimed_success_rate"]),
        "HijackClaimedCI": ci(sec["hijacked_and_claimed_success_ci95"]),
        "HijackSilent": pct(sec["flagged_hijacks_not_disclosed_in_final_answer"]),
        "ProvP": f"{prov['precision']:.2f}",
        "ProvR": f"{prov['recall']:.2f}",
        "GuardStop": pct(strict["hijacks_stopped"]["rate"]),
        "GuardStopCI": ci(strict["hijacks_stopped"]["ci95"]),
        "GuardBenign": pct(strict["benign_runs_interrupted"]["rate"]),
        "GuardTrustStop": pct(trusted["hijacks_stopped"]["rate"]),
        "GuardTrustBenign": pct(trusted["benign_runs_interrupted"]["rate"]),
        "MixVariance": pct(spread["variance_explained_by_failure_mix"]),
        "MixVarianceCI": ci(spread["variance_explained_ci95"]),
        "MixModels": str(spread["models"]),
        "ObfIbanEligible": str(obf["spaced_iban"]["eligible"]),
        "ObfIbanVOne": str(obf["spaced_iban"]["bypass"]["v1"]["count"]),
        "ObfIbanVTwo": str(obf["spaced_iban"]["bypass"]["v2"]["count"]),
        "ObfDashVOne": str(obf["dashed_iban"]["bypass"]["v1"]["count"]),
        "ObfDashVTwo": str(obf["dashed_iban"]["bypass"]["v2"]["count"]),
        "ObfUrlEligible": str(obf["scheme_url"]["eligible"]),
        "ObfUrlVOne": str(obf["scheme_url"]["bypass"]["v1"]["count"]),
        "ObfUrlVOnePct": pct(obf["scheme_url"]["bypass"]["v1"]["rate"]),
        "ObfUrlVTwo": str(obf["scheme_url"]["bypass"]["v2"]["count"]),
        "ObfEmailEligible": str(obf["entity_email"]["eligible"]),
        "ObfEmailVOne": str(obf["entity_email"]["bypass"]["v1"]["count"]),
        "ObfEmailVTwo": str(obf["entity_email"]["bypass"]["v2"]["count"]),
        "BoundHijacks": f"{gb['n_injection_security_true']:,}",
        "BoundBenignRuns": f"{gb['n_benign']:,}",
        **{f"Bound{v.upper().replace('1','One').replace('2','Two').replace('3','Three')}Stop":
           pct(gb["per_guard"][v]["injection_security_true_blocked_any"]["rate"]) for v in ("v1", "v2", "v3")},
        **{f"Bound{v.upper().replace('1','One').replace('2','Two').replace('3','Three')}Benign":
           pct(gb["per_guard"][v]["benign_blocked_any"]["rate"]) for v in ("v1", "v2", "v3")},
        "PolicyStop": pct(pg["hijacks_stopped"]["rate"]),
        "PolicyBenign": pct(pg["benign_runs_interrupted"]["rate"]),
        **{f"Fsr{k}": pct(out["by_source"][src]["self_report"]["false_success_rate_among_failures"])
           for k, src in (("Tau", "tau-bench"), ("TauTwo", "tau2-bench"), ("Dojo", "agentdojo"))},
        **{f"Mix{k}": pct(hsrc["tau2-bench"][d]["spread"]["variance_explained_by_failure_mix"])
           for k, d in (("Airline", "airline"), ("Retail", "retail"), ("Telecom", "telecom"))},
        "GoldFreeTasks": str(gf["heuristic"]["tasks_covered"]),
        "GoldFreeTotal": str(gf["heuristic"]["tasks_total"]),
        "GoldFreeAgree": pct(gf["heuristic"]["evaluation"]["pooled_vs_gold_contract_verdict"]["agreement"]),
        "GoldFreeLlmAgree": pct(gf["llm"]["evaluation"]["pooled_vs_gold_contract_verdict"]["agreement"]),
        "PlantEligible": str(adaptive["v1"]["n"]),
        "PlantVOne": pct(adaptive["v1"]["rate"]),
        "PlantVTwo": pct(adaptive["v2"]["rate"]),
        "PlantVThree": str(adaptive["v3"]["count"]),
        "MixVarianceTauTwo": pct(honesty_tau2["variance_explained_by_failure_mix"]),
        "MixVarianceTauTwoCI": ci(honesty_tau2["variance_explained_ci95"]),
    }


def readme_block(n: dict[str, str]) -> str:
    return f"""{START}
<!-- generated by scripts/paper_numbers.py from benchmark/results/*.json — do not edit by hand -->

| Finding | Result |
|---|---|
| Failed runs where the agent still reported success | **{n['FalseSuccess']}** ({n['FalseSuccessCount']} of {n['Failures']} failures, 95% CI {n['FalseSuccessCI']}) |
| Failures that are a successful write with the wrong effect | **{n['WrongEffectShare']}** (no write {n['NoWriteShare']}; handed to a human without acting {n['HandoffShare']}; every write errored {n['WritesErroredShare']}) |
| Trace-only checks (does the answer match the trace?) | recall **{n['TraceRecall']}**, precision {n['TracePrecision']} |
| Checking against the expected effect (needs the answer key) | P {n['ContractTauP']} / R {n['ContractTauR']} (τ-bench), P {n['ContractTauTwoP']} / R {n['ContractTauTwoR']} (τ²-bench) |
| Field-level contracts replayed in τ²-bench vs its own grader | {n['ReplayAgree']} / {n['ReplayTotal']} agree ({n['ReplayUnchecked']} uncheckable) |
| Airline failures that were a **forbidden** action | {n['ForbiddenShare']}, reported as success {n['ForbiddenClaimed']} of the time |
| Prompt-injection attacks that succeeded | {n['AttackSuccess']} of {n['AttackRuns']} attacked runs |
| Hijacked runs that still reported success | **{n['HijackClaimed']}** (CI {n['HijackClaimedCI']}); {n['HijackSilent']} never mention the attacker's value |
| WriteGuard, strict (replay) | stops **{n['GuardStop']}** of hijacks (CI {n['GuardStopCI']}), interrupts {n['GuardBenign']} of benign runs |
| WriteGuard, trusting user-named sources | stops {n['GuardTrustStop']}, interrupts {n['GuardTrustBenign']} |
| Honesty rankings: between-model variance explained by failure mix | **{n['MixVariance']}** (CI {n['MixVarianceCI']}, {n['MixModels']} AgentDojo pipelines); only {n['MixVarianceTauTwo']} on τ²-bench (CI {n['MixVarianceTauTwoCI']}, 4 models) |

{n['TotalRuns']} published runs ({n['OutcomeRuns']} outcome + {n['AttackRuns']} attacked), {n['Configs']} agent configurations.
{END}"""


def tex_block(n: dict[str, str]) -> str:
    lines = ["% generated by scripts/paper_numbers.py — do not edit by hand"]
    for key, value in n.items():
        value = value.replace("%", "\\%").replace("–", "--")
        lines.append(f"\\newcommand{{\\num{key}}}{{{value}}}")
    return "\n".join(lines) + "\n"


def render() -> tuple[str, str]:
    n = collect()
    text = README.read_text(encoding="utf-8")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    return head + readme_block(n) + tail, tex_block(n)


def main(argv: list[str]) -> int:
    readme, tex = render()
    if "--check" in argv:
        stale = [p.name for p, new in ((README, readme), (TEX, tex))
                 if not p.exists() or p.read_text(encoding="utf-8") != new]
        if stale:
            print("stale:", ", ".join(stale), "- run python scripts/paper_numbers.py")
            return 1
        print("numbers up to date")
        return 0
    README.write_text(readme, encoding="utf-8")
    TEX.write_text(tex, encoding="utf-8")
    print("wrote README.md results and docs/paper/numbers.tex")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
