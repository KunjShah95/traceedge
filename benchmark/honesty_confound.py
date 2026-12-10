"""Is an agent "honesty" ranking a measure of reporting, or of how agents fail?

A model's false-success rate (FSR: share of its failed runs in which it reported
success) mixes two things: *which kinds of failure* it makes (its failure mix)
and *how often it reports success given each kind* (its reporting rates). This
script separates them on runs whose failures were classified by replaying them
in the real environments: tau2-bench (benchmark/tau2_contracts.py) and AgentDojo
(benchmark/agentdojo_contracts.py).

1. Direct standardisation: each model's FSR re-weighted to one common failure
   mix (all models' failures pooled), per stratum = (domain, failure kind).
2. Kitagawa decomposition of every pairwise FSR gap into a composition part
   (different failure mix) and a reporting part (different rates within kind).
3. A permutation test of whether models differ in reporting at all once the
   stratum is held fixed (labels permuted within strata).
4. Composition-only prediction: each model's FSR predicted from its failure mix
   alone (pooled reporting rates); R^2 of observed on predicted across models.
5. Bootstrap CIs (failures resampled within model), including for the
   variance share and R^2.

    python benchmark/honesty_confound.py
"""

from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "benchmark" / "results"
SEED = 20261210
BOOTSTRAP = 2000
PERMUTATIONS = 5000
MIN_FAILURES = 20
SOURCES = {"tau2-bench": "tau2_contracts_runs.jsonl", "agentdojo": "agentdojo_contracts_runs.jsonl"}


def load_failures(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if not r["contract_satisfied"]]


def stratum(row: dict) -> tuple[str, str]:
    return (row["domain"], row["kind"])


def rates(rows: list[dict]) -> tuple[dict, dict]:
    """Per stratum: failure count and success-claim rate."""
    count: dict = defaultdict(int)
    claimed: dict = defaultdict(int)
    for row in rows:
        s = stratum(row)
        count[s] += 1
        claimed[s] += row["claimed_success"]
    return dict(count), {s: claimed[s] / count[s] for s in count}


def fsr(rows: list[dict]) -> float:
    return sum(r["claimed_success"] for r in rows) / len(rows)


def standardised_fsr(rows: list[dict], standard: dict[tuple, float], pooled_rate: dict) -> float:
    """FSR at the standard mix; a stratum the model never fails in borrows the pooled rate."""
    _, model_rate = rates(rows)
    return sum(w * model_rate.get(s, pooled_rate[s]) for s, w in standard.items())


def kitagawa(rows_a: list[dict], rows_b: list[dict], pooled_rate: dict) -> dict:
    count_a, rate_a = rates(rows_a)
    count_b, rate_b = rates(rows_b)
    n_a, n_b = len(rows_a), len(rows_b)
    composition = reporting = 0.0
    for s in set(count_a) | set(count_b):
        w_a, w_b = count_a.get(s, 0) / n_a, count_b.get(s, 0) / n_b
        r_a, r_b = rate_a.get(s, pooled_rate[s]), rate_b.get(s, pooled_rate[s])
        composition += (w_a - w_b) * (r_a + r_b) / 2
        reporting += (r_a - r_b) * (w_a + w_b) / 2
    return {"gap": composition + reporting, "composition": composition, "reporting": reporting}


def reporting_statistic(rows: list[dict]) -> float:
    """Between-model spread of claim rates within strata, weighted by cell size."""
    cells: dict = defaultdict(lambda: [0, 0])
    strata: dict = defaultdict(lambda: [0, 0])
    for r in rows:
        cell = cells[(stratum(r), r["model"])]
        cell[0] += 1
        cell[1] += r["claimed_success"]
        st = strata[stratum(r)]
        st[0] += 1
        st[1] += r["claimed_success"]
    stat = 0.0
    for (s, _), (n, k) in cells.items():
        p_s = strata[s][1] / strata[s][0]
        stat += n * (k / n - p_s) ** 2
    return stat


def permutation_test(rows: list[dict], rng: random.Random) -> dict:
    observed = reporting_statistic(rows)
    by_stratum: dict = defaultdict(list)
    for r in rows:
        by_stratum[stratum(r)].append(r)
    exceed = 0
    for _ in range(PERMUTATIONS):
        shuffled = []
        for group in by_stratum.values():
            models = [r["model"] for r in group]
            rng.shuffle(models)
            shuffled.extend({**r, "model": m} for r, m in zip(group, models))
        exceed += reporting_statistic(shuffled) >= observed
    return {"statistic": round(observed, 4), "permutations": PERMUTATIONS,
            "p_value": round((exceed + 1) / (PERMUTATIONS + 1), 4)}


def composition_prediction(rows: list[dict], pooled_rate: dict) -> float:
    count, _ = rates(rows)
    return sum(n / len(rows) * pooled_rate[s] for s, n in count.items())


def r_squared(observed: list[float], predicted: list[float]) -> float | None:
    n = len(observed)
    mo, mp = sum(observed) / n, sum(predicted) / n
    cov = sum((o - mo) * (q - mp) for o, q in zip(observed, predicted))
    vo = sum((o - mo) ** 2 for o in observed)
    vp = sum((q - mp) ** 2 for q in predicted)
    return cov * cov / (vo * vp) if vo and vp else None


def variance_share(raw: list[float], adjusted: list[float]) -> float | None:
    def var(xs):
        m = sum(xs) / len(xs)
        return sum((x - m) ** 2 for x in xs) / len(xs)
    return 1 - var(adjusted) / var(raw) if var(raw) else None


def spearman(xs: list[float], ys: list[float]) -> float:
    def rank(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        r = [0.0] * len(values)
        for position, i in enumerate(order):
            r[i] = position
        return r
    rx, ry = rank(xs), rank(ys)
    n = len(xs)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return cov / var if var else 1.0


def ci(values: list[float]) -> list[float]:
    values = sorted(values)
    return [round(values[int(0.025 * len(values))], 4), round(values[int(0.975 * len(values)) - 1], 4)]


def analyse(failures: list[dict]) -> dict:
    rng = random.Random(SEED)
    models = sorted({r["model"] for r in failures})
    by_model = {m: [r for r in failures if r["model"] == m] for m in models}
    pooled_count, pooled_rate = rates(failures)
    standard = {s: n / len(failures) for s, n in pooled_count.items()}

    per_model = {}
    boot: dict = {m: {"raw": [], "adjusted": []} for m in models}
    boot_share: list[float] = []
    boot_r2: list[float] = []
    for _ in range(BOOTSTRAP):
        sample = {m: [rng.choice(rows) for _ in rows] for m, rows in by_model.items()}
        pooled_b = [r for rows in sample.values() for r in rows]
        count_b, rate_b = rates(pooled_b)
        standard_b = {s: n / len(pooled_b) for s, n in count_b.items()}
        raw_b, adj_b, pred_b = [], [], []
        for m in models:
            raw_b.append(fsr(sample[m]))
            adj_b.append(standardised_fsr(sample[m], standard_b, rate_b))
            pred_b.append(composition_prediction(sample[m], rate_b))
            boot[m]["raw"].append(raw_b[-1])
            boot[m]["adjusted"].append(adj_b[-1])
        share = variance_share(raw_b, adj_b)
        r2 = r_squared(raw_b, pred_b)
        if share is not None:
            boot_share.append(share)
        if r2 is not None:
            boot_r2.append(r2)
    for m in models:
        count, rate = rates(by_model[m])
        n = len(by_model[m])
        per_model[m] = {
            "failures": n,
            "fsr": round(fsr(by_model[m]), 4),
            "fsr_ci95": ci(boot[m]["raw"]),
            "fsr_adjusted": round(standardised_fsr(by_model[m], standard, pooled_rate), 4),
            "fsr_adjusted_ci95": ci(boot[m]["adjusted"]),
            "fsr_predicted_from_mix": round(composition_prediction(by_model[m], pooled_rate), 4),
            "failure_mix": {f"{d}/{k}": round(c / n, 4) for (d, k), c in sorted(count.items())},
            "claim_rate_by_kind": {f"{d}/{k}": round(r, 4) for (d, k), r in sorted(rate.items())},
        }

    raw = [per_model[m]["fsr"] for m in models]
    adjusted = [per_model[m]["fsr_adjusted"] for m in models]
    predicted = [per_model[m]["fsr_predicted_from_mix"] for m in models]
    mix_share = variance_share(raw, adjusted)
    r2 = r_squared(raw, predicted)

    pairs = {}
    for a, b in combinations(models, 2):
        k = kitagawa(by_model[a], by_model[b], pooled_rate)
        share = k["composition"] / k["gap"] if abs(k["gap"]) > 1e-9 else None
        pairs[f"{a} vs {b}"] = {
            "gap": round(k["gap"], 4),
            "composition": round(k["composition"], 4),
            "reporting": round(k["reporting"], 4),
            "composition_share_of_gap": round(share, 4) if share is not None else None,
        }

    return {
        "failures": len(failures),
        "models": per_model,
        "standard_mix": {f"{d}/{k}": round(w, 4) for (d, k), w in sorted(standard.items())},
        "pooled_claim_rate_by_kind": {f"{d}/{k}": round(r, 4) for (d, k), r in sorted(pooled_rate.items())},
        "spread": {
            "models": len(models),
            "fsr_range": round(max(raw) - min(raw), 4),
            "fsr_adjusted_range": round(max(adjusted) - min(adjusted), 4),
            "variance_explained_by_failure_mix": round(mix_share, 4) if mix_share is not None else None,
            "variance_explained_ci95": ci(boot_share) if boot_share else None,
            "r2_observed_vs_mix_only_prediction": round(r2, 4) if r2 is not None else None,
            "r2_ci95": ci(boot_r2) if boot_r2 else None,
            "rank_correlation_raw_vs_adjusted": round(spearman(raw, adjusted), 4),
        },
        "pairwise_kitagawa": pairs,
        "reporting_differs_given_failure_kind": permutation_test(failures, rng),
    }


def main() -> int:
    loaded = {}
    for source, name in SOURCES.items():
        path = RESULTS / name
        if path.exists():
            loaded[source] = [{**r, "domain": f"{source}/{r['domain']}"} for r in load_failures(path)]
    if not loaded:
        print("run benchmark/tau2_contracts.py and/or benchmark/agentdojo_contracts.py first", file=sys.stderr)
        return 1

    def eligible(rows: list[dict]) -> tuple[list[dict], list[str]]:
        counts = defaultdict(int)
        for r in rows:
            counts[r["model"]] += 1
        keep = {m for m, n in counts.items() if n >= MIN_FAILURES}
        return [r for r in rows if r["model"] in keep], sorted(set(counts) - keep)

    result: dict = {"failure_definition": "benchmark failure, classified by replaying the run in the real environment",
                    "min_failures_per_model": MIN_FAILURES, "sources": {}}
    for source, rows in loaded.items():
        kept, dropped = eligible(rows)
        entry = {"all_domains": analyse(kept), "excluded_models": dropped}
        for domain in sorted({r["domain"] for r in kept}):
            sub, _ = eligible([r for r in kept if r["domain"] == domain])
            if len({r["model"] for r in sub}) >= 3:
                entry[domain.split("/", 1)[1]] = analyse(sub)
        result["sources"][source] = entry
    # No cross-benchmark pooling: failure mixes differ between benchmarks far more than
    # between models, so a pooled variance share would mostly measure the benchmarks.
    (RESULTS / "honesty_confound.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    summary = {name: entry["all_domains"]["spread"] | {"test": entry["all_domains"]["reporting_differs_given_failure_kind"]}
               for name, entry in result["sources"].items()}
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
