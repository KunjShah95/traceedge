# Live verify-then-repair pilot on tau2-bench (airline)

**Status: ran live.** 40 episodes (20 tasks × 2 arms), all through tau2's own
runner classes against the live airline environment. Total estimated spend
**$1.73** (token-based estimate at list prices; tau2/litellm reported no cost
for the OpenRouter model string) — well under the $8 cap. Hard caps enforced
in code: ≤20 tasks, ≤40 episodes, spend cap checked before every episode.

## Headline result (read this first)

| arm | episodes scored | tau2 reward (mean) | db_match rate | contract satisfied |
|---|---|---|---|---|
| control | 20 | 0.100 | 0.158 | 0.150 |
| repair | 19 (+1 error episode) | 0.211 | 0.278 | 0.263 |

Paired per-task reward delta (repair − control, 19 pairs): **+0.105 mean**
(+1 on 3 tasks, −1 on 1 task, 0 on 15).

**But the repair mechanism itself did not convert a single failure:**
`repair_succeeded = 0 / 14` valid attempts (15 attempted including one
provider-error episode). Within the repair arm, mean reward before vs after
the repair round is identical (**0.2105 → 0.2105**). The +0.105 paired delta
therefore reflects between-episode stochasticity (the repair arm's phase-1
episodes happened to pass on tasks 15/18/25 where the matched control
episodes failed, and lost task 12), **not** a demonstrated repair effect.
Repairs often made partial progress (e.g. task 21: missing effects 9 → 0,
leaving 3 unexpected changes; task 7: 7 → 2) but introduced wrong values or
collateral changes, so no attempted repair reached full contract satisfaction.

## Method

1. **Phase 1 (both arms, identical):** a normal tau2 half-duplex episode via
   `tau2.runner.build.build_text_orchestrator` + `orchestrator.run()` —
   `LLMAgent` + LLM user simulator, real airline tools, live DB.
2. **Contract check:** the gold-derived contract is evaluated against the
   *live* final DB (`orchestrator.environment`), no replay needed for the
   agent state. Gold expected state = replay of the task's gold actions on a
   fresh environment (same procedure as `benchmark/tau2_contracts.py`).
   - Authoritative verdict: `tau2_contracts.check_contract` on flattened
     snapshots (required effects + no-collateral-changes).
   - TraceEdge `Contract` (`src/traceedge/contracts.py`) built from the same
     required effects (scalar str/int/bool postconditions only; float/list/
     dict effects are skipped in that object but covered by the verdict).
3. **Repair arm only, if violated:** ONE feedback `UserMessage`, e.g.
   `state check failed: reservations.XEHM4B.cabin != 'business' (required
   effect missing; still 'basic_economy')` (≤10 lines + count), sent to the
   same agent continuing its conversation state. The agent may make tool
   calls (executed on the same live environment via `env.get_response`,
   exactly as the orchestrator does) for ≤8 generations; the round ends when
   the agent replies with text. No user simulator participates in the repair
   round (agent-only tool loop).
4. **Re-score:** appended trajectory → tau2 `evaluate_simulation` (reward
   includes db_match). Pre-repair reward of the repair arm is also recorded.

Config: domain `airline`, base split; model `openrouter/openai/gpt-4o-mini`
for both agent and user simulator (LiteLLM/OpenRouter; credentials loaded by
name from `C:\TRACEBUILD\.env` — only key *names* are recorded, never values);
temperature 0.0 both sides; seed 12345; tau2 imported from the checkout at
`C:\TRACEBUILD_data\tau2-bench` (v1.0.1), used read-only.

Task selection (deterministic): first 20 base-split airline tasks (by numeric
id) whose gold actions produce a non-empty DB diff:
`7, 8, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 29, 30, 32, 33`
(tasks 0–6, 9, 10, 13, … are no-op/verify tasks with empty gold diffs and were
skipped before the cap). One trial per task per arm.

## Validation checks (from the results file)

- Live contract verdict vs tau2 db_match, pre-repair: **agree 37 / 37**
  (where both present). Post-repair (repair arm): **agree 13 / 13**.
- TraceEdge `Contract` object vs flat verdict, pre-repair: agree 36 / 40.
  Disagreements are expected: its postconditions encode only `equals`
  required effects, so it cannot see `unexpected_change` violations or the
  skipped float/list effects.
- Termination: 37 user_stop, 2 max_steps (tasks 20, 32 repair arm),
  1 too_many_errors (task 23 control).

## Failure log (no fabricated numbers; error episodes kept in the JSON)

- Task 20 repair: provider `BadRequestError` from OpenRouter mid-repair
  (tool_call_id without response) after a max_steps phase 1; episode recorded
  with `error`, excluded from arm rates. This is the 1 error episode of 40.
- Two repair episodes hit max_steps with 203/299 messages and dominate cost
  (estimated $0.34 and $0.87; all other episodes ≤ $0.035). Total estimated
  spend $1.73 of the $8 cap.

## Limitations

Single trial per task/arm with a cheap model (control reward 0.10 on these
DB-effect tasks — floor effects limit measurable repair headroom); feedback
capped at 10 lines; one repair round of ≤8 generations; evaluator reward is
gated on termination reason by tau2 itself; costs are estimates (no reported
cost for `openrouter/openai/gpt-4o-mini` in this litellm version).

## Files

- `tau2_bootstrap.py` — tau2 checkout on `sys.path`, `TAU2_DATA_DIR`, `.env` keys by name.
- `gold_contracts.py` — gold snapshots/effects, TraceEdge contract, feedback builder (reuses `benchmark/tau2_contracts.py`).
- `repair_runner.py` — one episode: phase 1 → contract check → optional repair → re-score.
- `run_pilot.py` — CLI with caps, incremental writes, `--resume`, `--dry-run`.
- Results: `benchmark/results/live_repair_pilot.json` (meta, 40 episode records, summary).

## Run it

```powershell
# no-LLM smoke: imports + task selection + gold diffs
.venv\Scripts\python.exe -m benchmark.live_repair.run_pilot --dry-run --num-tasks 20

# full pilot (20 tasks x 2 arms = 40 episodes, ~$2 estimated, ~40 min)
.venv\Scripts\python.exe -m benchmark.live_repair.run_pilot --num-tasks 20 --arms control,repair

# continue an interrupted run (skips completed task/arm pairs)
.venv\Scripts\python.exe -m benchmark.live_repair.run_pilot --num-tasks 20 --arms control,repair --resume
```
