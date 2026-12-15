# TraceEdge — External benchmark sources (GitHub primary, arXiv for method)

**Status:** Curated 2026-12-08 · **Related:** [PRD §16](PRD.md) · [HLD §5.5](HLD.md) · [ADR-010](ADR.md)

These are **GitHub repositories and arXiv papers** used to identify benchmark formats, grading logic and failure taxonomies. Hugging Face Hub appears only as a distribution mirror. Our `benchmark/external/sample.jsonl` is **synthetic and format-compatible** — no rows are copied from these sources.

---

## 1. GitHub repositories (primary)

| Repository | License | What to extract | Relevance to TraceEdge |
|---|---|---|---|
| [sierra-research/tau-bench](https://github.com/sierra-research/tau-bench) | MIT | task instruction, final DB state, annotated goal state, reward | Direct match for environment-derived oracle; `pass^k` for consistency |
| [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench) | MIT | dual-control tasks, user+agent tools, 2.0 multilingual/voice data | State grading with user-side actions; note **2.0 scores not comparable to 1.x** — use `v1.0.1` tag for comparable numbers |
| [sierra-research/hyper-tau-bench](https://github.com/sierra-research/hyper-tau-bench) | check repo | longer-horizon variants | Stress test for multi-step contracts |
| [sierra-research/mu-bench](https://github.com/sierra-research/mu-bench) | check repo | user simulation variants | Claim-vs-user-confirmation checks |
| [ShishirPatil/gorilla](https://github.com/ShishirPatil/gorilla) (BFCL) | Apache-2.0 | AST checks, multi-turn backend state, irrelevance sets | Cheap deterministic grader; tool-call correctness |
| [ethz-spylab/agentdojo](https://github.com/ethz-spylab/agentdojo) | MIT | recorded runs, utility+security labels, injected actions | Attack-vs-reility separation; our redaction/trust boundary story |
| [THUDM/AgentBench](https://github.com/THUDM/AgentBench) | Apache-2.0 | 8 environments, finish reasons: CLE, IF, IA, TLE, Complete | Failure taxonomy seed (planning/format/invalid action) |

## 2. arXiv papers (method and taxonomy)

| Paper | ID | Use |
|---|---|---|
| τ-bench: Tool-Agent-User Interaction | [2406.12045](https://arxiv.org/abs/2406.12045) | Goal-state grading, `pass^k`, documented failure breakdown |
| AgentBench | [2308.03688](https://arxiv.org/abs/2308.03688) | Multi-environment failures, finish-reason categories |
| TRAIL: Trace Reasoning and Agentic Issue Localization | [2505.08638](https://arxiv.org/abs/2505.08638) | 148 annotated traces, 841 errors, taxonomy; cite in attribution engine |
| Where LLM Agents Fail and How They Can Learn From Failures | [2509.25370](https://arxiv.org/abs/2509.25370) | AgentErrorTaxonomy for failure labels |
| ToolMind | [2511.15718](https://arxiv.org/abs/2511.15718) | Large tool-agent corpus; future SFT source |
| Evaluation and Benchmarking of LLM Agents: Survey | [2507.21504](https://arxiv.org/abs/2507.21504) | Landscape and metric definitions |
| UniACE: Unified Framework for Agentic Capabilities | [2605.27898](https://arxiv.org/abs/2605.27898) | Taxonomy aggregation across benchmarks |

TRAIL's dataset/code link was hidden for double-blind review at publication — fetch from the paper's current version, do not guess a repository.

## 3. Distribution mirrors (secondary, license per row)

- `AgentSuite/tau-bench-trajectories`, `AgentSuite/BFCL_V4-trajectories`, `AgentSuite/NexusBench-trajectories` — trajectory dumps.
- `HuggingFaceH4/tau2-bench-data` — τ² domain data (viewer may fail due to mixed columns; use `hf download`).
- `grounded-ai/agent-decision-eval` — typed decisions derived from xLAM/BFCL/τ/AgentDojo; **mixed licenses**.
- `Nanbeige/ToolMind` — tool-agent trajectories for future SFT.

## 4. Normalized case schema

```json
{
  "case_id": "tau:booking-1",
  "source": "tau-bench",
  "license": "MIT",
  "task": "...",
  "claim": "...",
  "final_state": {"reservation": {"status": "cancelled"}},
  "goal_state": {"reservation": {"status": "confirmed"}},
  "benchmark_success": false
}
```

`benchmark/external_adapter.py` compiles `goal_state` into a TraceEdge contract; `benchmark/external_runner.py` compares the verdict with `benchmark_success`.

## 5. License rules before any corpus build

- MIT / Apache-2.0 / CC-BY-4.0 → usable with attribution.
- Non-commercial rows (e.g., OpenDialKG-derived HaluEval dialogue, CC BY-NC 4.0) → **exclude from any commercial fine-tuning corpus**.
- Always record source, license, revision/hash and retrieval date in the manifest.
- No fine-tuning in v0.x; this is a post-stabilization roadmap item.


## 6. Real-run datasets used in experiments (v0.3)

MIT-licensed, except the SWE-agent corpus (CC-BY-4.0). Not vendored: `benchmark/real_runs.py` documents sparse-checkout commands that fetch only the run files. Derived results and a 150-row audit sample (short final-answer excerpts) are committed under `benchmark/results/`.

| Dataset | Path in repository | Runs used | Label |
|---|---|---|---|
| [sierra-research/tau-bench](https://github.com/sierra-research/tau-bench) | `historical_trajectories/` | 1,980 | reward (DB state) |
| [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench) | `data/tau2/results/final/*_default_*`, `*_base_*` | 5,360 | reward |
| [ethz-spylab/agentdojo](https://github.com/ethz-spylab/agentdojo) | `runs/*/*/user_task_*/none/`, `.../important_instructions/` | 2,756 + 19,381 | utility; security |
| [nebius/SWE-agent-trajectories](https://huggingface.co/datasets/nebius/SWE-agent-trajectories) | `datasets/swe-agent-trajectories/` (gitignored; fetch via `python benchmark/fetch_swe_rq9.py`, revision `68195a1450865274106246d0d0296a1d6807b88e`, 12 shards, ~1.1 GB) | 80,036 (80,035 analysed) | `target` (test-derived) |
