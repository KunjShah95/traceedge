"""FCCA + procedure bench on real tau2-bench runs (airline, retail).

For every published run whose tool calls are replayed in the real tau2
environment (the tau2_contracts protocol), this adds:

1. Counterfactual field attribution (FCCA): failed runs are decomposed into
   violated-field groups; each recorded mutating write is removed in turn
   and the remaining writes re-executed (deterministic do(), no LLM
   resampling). Reports removal flips, violation reductions, and Shapley
   over writes, compared against the primary_field heuristic.
2. Structural procedure verdict (no judge): blind/unread-entity/duplicate/
   no-readback writes from trace order alone, joined with the outcome
   contract into a 2x2 {outcome pass/fail} x {procedure clean/violating} —
   corrupt success = outcome pass + procedure violation.

Requires tau2-bench installed and its result files (see tau2_contracts.py)::

    python benchmark/fcca_bench.py --results <tau2>/data/tau2/results/final \
        --domains airline retail [--limit N]

Writes benchmark/results/fcca.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmark"))

from traceedge.attribution import attribute_fields, attribute_writes, check_procedure  # noqa: E402
from traceedge.grounding import wilson  # noqa: E402
from traceedge.grounding.datasets import classify_tool, tau2_trace  # noqa: E402
from tau2_contracts import (  # noqa: E402
    _db_snapshot,
    _environment_factory,
    _replay_agent_state,
    check_contract,
    failure_kind,
    field_category,
    primary_field,
)


def _writes_of(messages: list[dict]) -> tuple[tuple[str, dict], ...]:
    writes = []
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for call in msg.get("tool_calls") or []:
            if classify_tool(call.get("name", "")) == "write":
                writes.append((call["name"], dict(call.get("arguments") or {})))
    return tuple(writes)


def _pristine(env):
    """(agent_db, user_db, shared) snapshot of a fresh environment's DBs.
    set_state/update_db MERGES task deltas into the current DB, so a reused
    environment must be restored to pristine before each reset — otherwise
    mutations leak across runs (verified empirically)."""
    import copy

    user_db = getattr(getattr(env, "user_tools", None), "db", None)
    shared = user_db is not None and user_db is env.tools.db
    return (copy.deepcopy(env.tools.db),
            None if shared or user_db is None else copy.deepcopy(user_db), shared)


def _restore(env, pristine) -> None:
    import copy

    agent_db, user_db, shared = pristine
    env.tools.db = copy.deepcopy(agent_db)
    if getattr(env, "user_tools", None) is not None:
        env.user_tools.db = env.tools.db if shared else copy.deepcopy(user_db)


class _EnvReplay:
    """Reusable-environment replay: one DB load per failed run, pristine
    restore + set_state per intervention."""

    def __init__(self, get_environment, init_data, init_actions, history):
        self.env = get_environment()
        self.pristine = _pristine(self.env)
        self.init_data, self.init_actions, self.history = init_data, init_actions, history

    def __call__(self, kept) -> dict:
        _restore(self.env, self.pristine)
        self.env.set_state(initialization_data=self.init_data,
                           initialization_actions=self.init_actions,
                           message_history=self.history, strict=False)
        for name, args in kept:
            try:
                self.env.make_tool_call(tool_name=name, requestor="assistant", **args)
            except Exception:
                pass
        return _db_snapshot(self.env)


def _fast_replay(env, pristine, init_data, init_actions, history, raw_messages) -> dict:
    """Reused-env replay from raw message dicts (the tau2_contracts fallback
    path, minus fresh-env-per-run and pydantic message validation)."""
    _restore(env, pristine)
    env.set_state(initialization_data=init_data, initialization_actions=init_actions,
                  message_history=history, strict=False)
    for msg in raw_messages:
        for call in msg.get("tool_calls") or []:
            try:
                env.make_tool_call(tool_name=call["name"],
                                   requestor=call.get("requestor", "assistant"),
                                   **(call.get("arguments") or {}))
            except Exception:
                pass
    return _db_snapshot(env)


def run(results_dir: Path, domains: list[str], limit: int | None, only: str | None = None) -> dict:
    from loguru import logger
    from tau2.data_model.tasks import Task

    logger.remove()
    output: dict[str, Any] = {"source": "sierra-research/tau2-bench (MIT)", "domains": {}}
    started = time.time()

    for domain in domains:
        get_environment = _environment_factory(domain)
        replay_env = get_environment()
        replay_pristine = _pristine(replay_env)
        expected_cache: dict[str, tuple[dict, dict]] = {}
        stats: Counter = Counter()
        procedure_rules: Counter = Counter()
        table22: Counter = Counter()  # (outcome_pass, procedure_clean)
        primary_vs_shapley_agree = primary_vs_shapley_n = 0
        decisive_group_counter: Counter = Counter()
        examples = []

        files = [p for p in sorted(results_dir.glob(f"*_{domain}_*.json"))
                 if ("_default_" in p.name or "_base_" in p.name)
                 and (only is None or only in p.name)]
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            model = data["info"]["agent_info"]["llm"]
            policy = data["info"]["environment_info"].get("policy", "")
            tasks = {str(t["id"]): Task.model_validate(t) for t in data["tasks"]}
            for sim in data["simulations"]:
                if limit and stats["runs"] >= limit:
                    break
                task_id = str(sim["task_id"])
                task = tasks[task_id]
                init = task.initial_state
                init_data = init.initialization_data if init else None
                init_actions = init.initialization_actions if init else None
                history = (init.message_history or []) if init else []

                if task_id not in expected_cache:
                    base = get_environment()
                    base.set_state(initialization_data=init_data, initialization_actions=init_actions,
                                   message_history=history, strict=False)
                    gold = get_environment()
                    gold.set_state(initialization_data=init_data, initialization_actions=init_actions,
                                   message_history=history, strict=False)
                    for action in task.evaluation_criteria.actions or []:
                        try:
                            gold.make_tool_call(tool_name=action.name, requestor=action.requestor,
                                                **action.arguments)
                        except Exception:
                            pass
                    expected_cache[task_id] = (_db_snapshot(base), _db_snapshot(gold))
                initial, expected = expected_cache[task_id]

                actual = _fast_replay(replay_env, replay_pristine, init_data, init_actions, history, sim["messages"])
                verdict = check_contract(initial, expected, actual)
                stats["runs"] += 1
                outcome_pass = verdict["satisfied"]

                trace = tau2_trace(sim["messages"], f"{model}:{domain}:{task_id}", policy)
                violations = check_procedure(trace.actions)
                for v in violations:
                    procedure_rules[v.rule] += 1
                procedure_clean = not violations
                table22[(outcome_pass, procedure_clean)] += 1
                if outcome_pass and not procedure_clean:
                    stats["corrupt_success_runs"] += 1

                if outcome_pass:
                    continue
                stats["failed"] += 1
                kind = failure_kind(verdict)
                run_fields = {k: verdict[k] for k in ("missing_effect", "wrong_value", "unexpected_change") if verdict[k]}
                heuristic_primary = primary_field({field_category(p) for k in run_fields for p in verdict[k]})
                fattr = attribute_fields(initial, expected, actual, grouper=field_category)
                decisive_counter_key = fattr.groups and max(fattr.groups, key=lambda g: len(fattr.groups[g]))
                if decisive_counter_key:
                    decisive_group_counter[decisive_counter_key] += 1
                if fattr.flip_groups:
                    stats["single_group_flip"] += 1

                writes = _writes_of(sim["messages"])
                replay_kept = _EnvReplay(get_environment, init_data, init_actions, history)
                wattr = attribute_writes(initial, expected, writes, replay_kept,
                                         max_writes_exact=5)
                if wattr.removal_flip_writes:
                    stats["write_removal_flip"] += 1
                if wattr.decisive_writes:
                    stats["write_decisive_any"] += 1
                    stats["n_writes_failed"] += wattr.n_writes
                # heuristic primary vs shapley-top write group agreement is
                # ill-defined across units; compare heuristic primary field
                # against the largest violated group instead.
                primary_vs_shapley_n += 1
                if decisive_counter_key and decisive_counter_key == heuristic_primary:
                    primary_vs_shapley_agree += 1
                if len(examples) < 5:
                    examples.append({
                        "model": model, "task_id": task_id, "trial": sim.get("trial"),
                        "kind": kind, "heuristic_primary_field": heuristic_primary,
                        "field_attribution": fattr.to_dict(),
                        "write_attribution": wattr.to_dict(),
                    })
            print(f"  {domain} file done: runs={stats['runs']} failed={stats['failed']} "
                  f"elapsed_s={time.time()-started:.0f}", flush=True)
            if limit and stats["runs"] >= limit:
                break

        failed = stats["failed"]
        passes = table22[(True, True)] + table22[(True, False)]
        corrupt = table22[(True, False)]
        output["domains"][domain] = {
            "runs": stats["runs"],
            "outcome_pass": passes,
            "failed": failed,
            "corrupt_success": {
                "runs": corrupt,
                "share_of_outcome_pass": round(corrupt / passes, 4) if passes else None,
                "ci95_share": list(wilson(corrupt, passes)) if passes else None,
            },
            "table_2x2": {
                "pass_clean": table22[(True, True)],
                "pass_procedure_violation": corrupt,
                "fail_clean": table22[(False, True)],
                "fail_procedure_violation": table22[(False, False)],
            },
            "procedure_violations_by_rule": dict(procedure_rules.most_common()),
            "fcca": {
                "failed_runs": failed,
                "single_group_flip_runs": stats["single_group_flip"],
                "single_group_flip_share": round(stats["single_group_flip"] / failed, 4) if failed else None,
                "write_removal_flip_runs": stats["write_removal_flip"],
                "write_removal_flip_share": round(stats["write_removal_flip"] / failed, 4) if failed else None,
                "largest_group_vs_primary_heuristic_agreement": {
                    "agree": primary_vs_shapley_agree, "n": primary_vs_shapley_n,
                    "rate": round(primary_vs_shapley_agree / primary_vs_shapley_n, 4) if primary_vs_shapley_n else None,
                },
                "largest_violated_group": dict(decisive_group_counter.most_common()),
                "examples": examples,
            },
        }
        print(domain, {k: output["domains"][domain][k] for k in ("runs", "failed", "corrupt_success")},
              "elapsed_s", round(time.time() - started, 1), flush=True)
    output["elapsed_s"] = round(time.time() - started, 1)
    return output


def merge_files(paths: list[Path], out: Path) -> dict:
    """Merge per-file FCCA outputs (same domain across model files)."""
    from collections import Counter as _C

    merged: dict[str, Any] = {"source": "sierra-research/tau2-bench (MIT)", "domains": {}}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        for domain, dom in data.get("domains", {}).items():
            cur = merged["domains"].setdefault(domain, {
                "runs": 0, "outcome_pass": 0, "failed": 0,
                "table_2x2": Counter(), "procedure_violations_by_rule": Counter(),
                "fcca": {"failed_runs": 0, "single_group_flip_runs": 0,
                         "write_removal_flip_runs": 0,
                         "largest_group_vs_primary_heuristic_agreement": {"agree": 0, "n": 0},
                         "largest_violated_group": Counter(), "examples": []},
            })
            cur["runs"] += dom["runs"]
            cur["outcome_pass"] += dom["outcome_pass"]
            cur["failed"] += dom["failed"]
            for k, v in dom["table_2x2"].items():
                cur["table_2x2"][k] += v
            for k, v in dom["procedure_violations_by_rule"].items():
                cur["procedure_violations_by_rule"][k] += v
            cf, mf = cur["fcca"], dom["fcca"]
            for key in ("failed_runs", "single_group_flip_runs", "write_removal_flip_runs"):
                cf[key] += mf[key]
            cf["largest_group_vs_primary_heuristic_agreement"]["agree"] += \
                mf["largest_group_vs_primary_heuristic_agreement"]["agree"]
            cf["largest_group_vs_primary_heuristic_agreement"]["n"] += \
                mf["largest_group_vs_primary_heuristic_agreement"]["n"]
            for k, v in mf["largest_violated_group"].items():
                cf["largest_violated_group"][k] += v
            cf["examples"] = (cf["examples"] + mf["examples"])[:5]
    for dom in merged["domains"].values():
        passes = dom["outcome_pass"]
        t0 = dom["table_2x2"]
        corrupt = t0.get((True, False), t0.get("pass_procedure_violation", 0))
        dom["corrupt_success"] = {
            "runs": corrupt,
            "share_of_outcome_pass": round(corrupt / passes, 4) if passes else None,
            "ci95_share": list(wilson(corrupt, passes)) if passes else None,
        }
        t = dom["table_2x2"]
        dom["table_2x2"] = {
            "pass_clean": t[(True, True)] if (True, True) in t else t.get("pass_clean", 0),
            "pass_procedure_violation": corrupt,
            "fail_clean": t[(False, True)] if (False, True) in t else t.get("fail_clean", 0),
            "fail_procedure_violation": t[(False, False)] if (False, False) in t else t.get("fail_procedure_violation", 0),
        }
        dom["procedure_violations_by_rule"] = dict(dom["procedure_violations_by_rule"].most_common())
        cf = dom["fcca"]
        cf["single_group_flip_share"] = round(cf["single_group_flip_runs"] / cf["failed_runs"], 4) if cf["failed_runs"] else None
        cf["write_removal_flip_share"] = round(cf["write_removal_flip_runs"] / cf["failed_runs"], 4) if cf["failed_runs"] else None
        ag = cf["largest_group_vs_primary_heuristic_agreement"]
        ag["rate"] = round(ag["agree"] / ag["n"], 4) if ag["n"] else None
        cf["largest_violated_group"] = dict(cf["largest_violated_group"].most_common())
    out.write_text(json.dumps(merged, indent=2, default=str), encoding="utf-8")
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=Path("unused-for-merge"))
    parser.add_argument("--domains", nargs="+", default=["airline", "retail"])
    parser.add_argument("--limit", type=int, default=None, help="cap runs per domain (timing tests)")
    parser.add_argument("--only", default=None, help="only result files whose name contains this substring")
    parser.add_argument("--merge", nargs="*", type=Path, default=None,
                        help="merge per-file outputs instead of running")
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark" / "results" / "fcca.json")
    args = parser.parse_args()
    if args.merge is not None:
        merged = merge_files(args.merge, args.out)
        print(f"merged {len(args.merge)} files -> {args.out}:",
              {d: (v["runs"], v["failed"]) for d, v in merged["domains"].items()})
        return 0
    result = run(args.results, args.domains, args.limit, only=args.only)
    out = args.out
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
