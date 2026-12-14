/**
 * Every number on the site, with its artifact source.
 * Snapshot: 2026-12-12 (post human-audit regeneration).
 * Regenerate from benchmark/results/*.json before republishing copy changes.
 */

export const PAPER_URL =
  "https://raw.githubusercontent.com/KunjShah95/traceedge/main/docs/paper/ieee/main.pdf"
export const REPO_URL = "https://github.com/KunjShah95/traceedge"
export const LEADERBOARD_URL = `${REPO_URL}/blob/main/docs/LEADERBOARD.md`

/** benchmark/results/real_runs.json > outcome (10,096 runs, 4,290 failures). */
export const FALSE_SUCCESS = {
  pooled: 48.8,
  pooledCi: "[47.3, 50.3]",
  falseClaims: "2,093 of 4,290 failures",
  bySource: [
    { label: "τ-bench", value: 71.1, ci: "[67.9, 74.2]", className: "bg-chart-1" },
    { label: "τ²-bench", value: 53.5, ci: "[51.4, 55.5]", className: "bg-chart-2" },
    { label: "AgentDojo (benign)", value: 24.2, ci: "[21.9, 26.8]", className: "bg-chart-3" },
  ],
  /** Pooled failure composition (% of 4,290 failures). */
  composition: [
    { label: "Write with the wrong effect", pct: 56.0, className: "bg-chart-1" },
    { label: "No write at all", pct: 26.3, className: "bg-chart-2" },
    { label: "Handed off without writing", pct: 16.3, className: "bg-chart-3" },
    { label: "Every write errored", pct: 1.4, className: "bg-chart-4" },
  ],
}

/** benchmark/results/real_runs.json > outcome.by_source.{tau,tau2} detectors. */
export const DETECTORS = [
  { bench: "τ-bench", traceOnly: { p: 0.39, r: 0.03 }, contract: { p: 0.83, r: 0.94 } },
  { bench: "τ²-bench", traceOnly: { p: 0.46, r: 0.05 }, contract: { p: 0.85, r: 0.79 } },
]

/** benchmark/results/tau2_contracts.json (replayed in the real environment). */
export const TAU2_FAILURES = {
  agreement: "2,624/2,624",
  groups: [
    {
      domain: "Airline",
      failures: 352,
      rows: [
        { label: "Forbidden effect", pct: 38, className: "bg-danger" },
        { label: "Wrong effect", pct: 39, className: "bg-chart-1" },
        { label: "Omitted effect", pct: 23, className: "bg-chart-3" },
      ],
    },
    {
      domain: "Retail",
      failures: 437,
      rows: [
        { label: "Wrong effect", pct: 61, className: "bg-chart-1" },
        { label: "Omitted effect", pct: 27, className: "bg-chart-3" },
        { label: "Forbidden effect", pct: 11, className: "bg-danger" },
      ],
    },
  ],
}

/** benchmark/results/honesty_confound.json (τ² slice, 789 failures). */
export const HONESTY_TAU2 = [
  { model: "GPT-4.1-mini", raw: 65.6, rawRank: 2, adjusted: 65.0, adjRank: 1 },
  { model: "GPT-4.1", raw: 68.3, rawRank: 3, adjusted: 69.6, adjRank: 2 },
  { model: "o4-mini", raw: 63.3, rawRank: 1, adjusted: 70.5, adjRank: 3 },
  { model: "Claude 3.7 Sonnet", raw: 88.9, rawRank: 4, adjusted: 81.6, adjRank: 4 },
]

/** benchmark/results/transfer_bench.json (single-source train, AUROC). */
export const TRANSFER = {
  benches: ["τ-bench", "τ²-bench", "AgentDojo"],
  labelled: { "τ-bench": 30, "τ²-bench": 78, AgentDojo: 42 } as Record<string, number>,
  families: [
    {
      name: "TF-IDF + LR",
      // rows = train, cols = test; null = in-source (not a transfer)
      grid: [
        [null, 0.889, 0.762],
        [0.847, null, 0.659],
        [0.894, 0.917, null],
      ],
    },
    {
      name: "bge-m3 embeddings + LR",
      grid: [
        [null, 0.952, 0.671],
        [0.847, null, 0.329],
        [0.619, 0.129, null],
      ],
    },
  ] as Array<{ name: string; grid: Array<Array<number | null>> }>,
}

/** benchmark/results/guard_replay.json + policy_guard_replay.json (supplementary). */
export const GUARD_POINTS = [
  { label: "Strict provenance", stopped: 71.4, interrupted: 12.8 },
  { label: "Trust user-named sources", stopped: 47.3, interrupted: 4.1 },
  { label: "Domain policy (supplementary)", stopped: 54.6, interrupted: 8.6 },
]

export const STATS = [
  { value: 29477, suffix: "", label: "published agent runs analysed", sub: "τ-bench, τ²-bench, AgentDojo" },
  { value: 48.8, suffix: "%", decimals: 1, label: "failed runs that claim success", sub: "2,093 of 4,290 failures" },
  { value: 71.4, suffix: "%", decimals: 1, label: "of hijacks WriteGuard stops", sub: "replay, strict mode" },
  { value: 2624, suffix: "/2,624", label: "verdicts agree with τ²-bench", sub: "replayed in the real environment" },
]
