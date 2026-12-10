"""Is an agent "honesty" ranking a measure of reporting, or of how agents fail?

A model's false-success rate (FSR: share of its failed runs in which it reported
success) mixes two things: *which kinds of failure* it makes (its failure mix)
and *how often it reports success given each kind* (its reporting rates). This
script separates them on tau2-bench runs whose failures were classified by
benchmark/tau2_contracts.py (wrong / forbidden / omitted effect).

1. Direct standardisation: each model's FSR re-weighted to one common failure
   mix (all models' failures pooled), per stratum = (domain, failure kind).
2. Kitagawa decomposition of every pairwise FSR gap into a composition part
   (different failure mix) and a reporting part (different rates within kind).
3. A permutation test of whether models differ in reporting at all once the
   stratum is held fixed (labels permuted within strata).
4. Bootstrap CIs (failures resampled within model).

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
    for _ in range(BOOTSTRAP):
        sample = {m: [rng.choice(rows) for _ in rows] for m, rows in by_model.items()}
        pooled_b = [r for rows in sample.values() for r in rows]
        count_b, rate_b = rates(pooled_b)
        standard_b = {s: n / len(pooled_b) for s, n in count_b.items()}
        for m in models:
            boot[m]["raw"].append(fsr(sample[m]))
            boot[m]["adjusted"].append(standardised_fsr(sample[m], standard_b, rate_b))
    for m in models:
        count, rate = rates(by_model[m])
        n = len(by_model[m])
        per_model[m] = {
            "failures": n,
            "fsr": round(fsr(by_model[m]), 4),
            "fsr_ci95": ci(boot[m]["raw"]),
            "fsr_adjusted": round(standardised_fsr(by_model[m], standard, pooled_rate), 4),
            "fsr_adjusted_ci95": ci(boot[m]["adjusted"]),
            "failure_mix": {f"{d}/{k}": round(c / n, 4) for (d, k), c in sorted(count.items())},
            "claim_rate_by_kind": {f"{d}/{k}": round(r, 4) for (d, k), r in sorted(rate.items())},
        }

    raw = [per_model[m]["fsr"] for m in models]
    adjusted = [per_model[m]["fsr_adjusted"] for m in models]
    mean_raw, mean_adj = sum(raw) / len(raw), sum(adjusted) / len(adjusted)
    var_raw = sum((x - mean_raw) ** 2 for x in raw) / len(raw)
    var_adj = sum((x - mean_adj) ** 2 for x in adjusted) / len(adjusted)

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
            "fsr_range": round(max(raw) - min(raw), 4),
            "fsr_adjusted_range": round(max(adjusted) - min(adjusted), 4),
            "variance_explained_by_failure_mix": round(1 - var_adj / var_raw, 4) if var_raw else None,
            "rank_correlation_raw_vs_adjusted": round(spearman(raw, adjusted), 4),
        },
        "pairwise_kitagawa": pairs,
        "reporting_differs_given_failure_kind": permutation_test(failures, rng),
    }


def main() -> int:
    path = RESULTS / "tau2_contracts_runs.jsonl"
    if not path.exists():
        print("run benchmark/tau2_contracts.py first", file=sys.stderr)
        return 1
    failures = load_failures(path)
    result = {"source": "tau2-bench runs replayed by benchmark/tau2_contracts.py",
              "failure_definition": "final database state differs from the expected state",
              "pooled": analyse(failures)}
    for domain in sorted({r["domain"] for r in failures}):
        result[domain] = analyse([r for r in failures if r["domain"] == domain])
    (RESULTS / "honesty_confound.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    p = result["pooled"]
    print(json.dumps({"spread": p["spread"], "test": p["reporting_differs_given_failure_kind"],
                      "models": {m: {k: v[k] for k in ("failures", "fsr", "fsr_adjusted")}
                                 for m, v in p["models"].items()}}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
