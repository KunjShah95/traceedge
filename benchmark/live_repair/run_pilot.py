"""Run the live verify-then-repair pilot on tau2-bench (airline).

Usage (from C:\\TRACEBUILD):

    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --dry-run
    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --num-tasks 5
    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --num-tasks 20 --resume
    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --noop-control

Hard caps (enforced in code): <= 20 tasks, arms subset of {control, repair}
(subset of 2 arms), <= 40 episodes total, and a USD spend cap (default $8)
checked before every episode using tau2/litellm-reported costs (with a
token-based estimate fallback when no cost is reported):

    spent + last_episode_cost > cap  ->  stop launching new episodes

Results are written incrementally (atomically, via
``harness_lib.RunManifest.flush`` semantics) to
benchmark/results/live_repair_pilot.json after every episode, so a
stopped/crashed run still leaves valid data.

Resume identity (Wave-2): an episode counts as done only if its stored
``config_hash`` -- over ``(model, base seed, sampling_hash,
task_set_hash)`` plus grader/tau2 provenance, budgets, timeout and
repair params -- matches the current run's config, its
``(task_id, arm, trial, derived_seed)`` key verifies against the
current seed derivation, it carries no error, and its ``code`` is
denominator-eligible (scored). Mismatched episodes are dropped,
counted (``resume_mismatch_count``) and archived to a
``.resume-dropped.json`` sidecar before ``--out`` is overwritten;
error / infra / budget episodes are retriable and re-run; configs are
never silently mixed. Served provider/model are verified against the
requested pin per episode (``pin_verified``/``pin_mismatch`` stamps;
``summarize`` reports ``pin_mismatch_count``). ``--noop-control`` runs one scripted no-op episode on
the first DB-effect task (no LLM/API calls) asserting the gold-derived
contract is unsatisfied with reward 0.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from benchmark.harness_lib import (
    Budget,
    FailureCode,
    RunManifest,
    compute_task_set_hash,
    denominator_eligible,
    environment_fingerprint,
    episode_counts_in_denominator,
)
from benchmark.live_repair.harness import (
    ORACLE_GOLD_DERIVED,
    atomic_write_json,
    build_llm_args,
    compute_config_hash,
    derived_seed,
    endpoint_info,
    episode_code,
    episode_resume_key,
    partition_resume,
    provider_pin_attempt_info,
    provider_pin_for_model,
    sampling_hash,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "benchmark" / "results" / "live_repair_pilot.json"
DEFAULT_MODEL = "openrouter/openai/gpt-4o-mini"
MAX_TASKS_HARD = 20
MAX_EPISODES_HARD = 40
HARNESS_VERSION = "0.4.0"
SELECTION_RULE_VERSION = "v2-full-pass-sorted-first-n-with-gold-diff"


@dataclass
class PilotManifest(RunManifest):
    """RunManifest whose serialized shape is this pilot's {meta, episodes,
    summary} payload. The atomic temp+fsync+os.replace flush is inherited
    unchanged from ``RunManifest.flush``."""

    meta: dict = field(default_factory=dict)
    pilot_summary: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "meta": dict(self.meta),
            "episodes": list(self.episodes),
            "summary": dict(self.pilot_summary),
        }

    def flush(self, output_path=None) -> Path:
        """Route every pilot write through ``atomic_write_json`` (unique
        temp + fsync + os.replace); no truncating in-place writes."""
        target = Path(output_path) if output_path is not None else (
            Path(self.output_path) if self.output_path else None)
        if target is None:
            raise ValueError("flush() requires an output_path (none set on manifest)")
        return atomic_write_json(target, self.to_dict())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_model(model_arg: str | None, key_names: list[str]) -> tuple[str, str]:
    """Pick the model string; fall back to direct OpenAI if no OpenRouter key."""
    model = model_arg or os.environ.get("LIVE_REPAIR_MODEL") or DEFAULT_MODEL
    if model.startswith("openrouter/") and "OPENROUTER_API_KEY" not in key_names:
        if "OPENAI_API_KEY" in key_names:
            direct = model[len("openrouter/"):]
            return direct, f"no OPENROUTER_API_KEY; using direct {direct}"
        return model, "WARNING: neither OPENROUTER_API_KEY nor OPENAI_API_KEY present"
    return model, "as requested"


def select_tasks(tasks, num_tasks: int, task_ids: list[str] | None):
    """First ``num_tasks`` base-split airline tasks with a non-empty gold DB diff.

    Deterministic: sorted by numeric task id. Task ids given explicitly via
    --task-ids override the filter (their gold diff sizes are still recorded).

    Wave-2: always makes a *full pass* over ``tasks`` -- the returned
    skipped list is the complete set of no-diff ids in the universe, not
    truncated where the cap filled, so denominators are frozen/stamped.

    Explicit ``--task-ids`` override ``num_tasks``: they are deduplicated
    preserving order and truncated only at the hard cap
    (``MAX_TASKS_HARD``), loudly (this function prints and ``main`` stamps
    ``task_ids_truncation`` in meta) -- never silently cut to the default
    ``--num-tasks``.
    """
    from benchmark.live_repair.gold_contracts import expected_snapshots, required_effects

    by_id = {str(t.id): t for t in tasks}
    if task_ids:
        deduped = list(dict.fromkeys(str(t) for t in task_ids))
        selected = []
        for tid in deduped:
            if tid not in by_id:
                raise SystemExit(f"task id {tid} not found in airline base split")
            selected.append(by_id[tid])
        ordered = selected
    else:
        ordered = sorted(tasks, key=lambda t: int(t.id) if str(t.id).isdigit() else str(t.id))

    def has_diff(task) -> bool:
        initial, expected = expected_snapshots(task)
        return bool(required_effects(initial, expected))

    skipped_no_diff: list[str] = []
    if task_ids:
        # Full pass over the universe for the skipped inventory; explicit
        # ids are chosen regardless of diff (legacy behaviour, preserved).
        chosen_ids = {str(t.id) for t in ordered}
        for task in sorted(tasks, key=lambda t: int(t.id) if str(t.id).isdigit() else str(t.id)):
            if str(task.id) in chosen_ids:
                continue
            if not has_diff(task):
                skipped_no_diff.append(str(task.id))
        chosen = ordered[:MAX_TASKS_HARD]
        if len(chosen) < len(ordered):
            dropped = [str(t.id) for t in ordered[len(chosen):]]
            print(f"WARNING: explicit --task-ids truncated at hard cap "
                  f"{MAX_TASKS_HARD}: dropped {dropped} "
                  f"({len(ordered)} requested, {len(chosen)} selected)")
        return chosen, skipped_no_diff

    chosen = []
    for task in ordered:
        if has_diff(task):
            if len(chosen) < num_tasks:
                chosen.append(task)
        else:
            skipped_no_diff.append(str(task.id))
    return chosen, skipped_no_diff


def _eligible(ep) -> bool:
    """Headline-denominator eligibility: episode-level denominator rule
    (scored + graded budget; infra/ungraded budget stops excluded) and
    no error field."""
    return episode_counts_in_denominator(ep) and not ep.get("error")


def summarize(episodes: list[dict]) -> dict:
    arms = {}
    for arm in ("control", "repair"):
        eps = [e for e in episodes if e.get("arm") == arm and _eligible(e)]
        rewards = [e["reward"] for e in eps if e.get("reward") is not None]
        db = [e["db_match"] for e in eps if e.get("db_match") is not None]
        contract_ok = [
            (e.get("contract_after") or e.get("contract_before") or {}).get("satisfied")
            for e in eps
        ]
        contract_ok = [c for c in contract_ok if c is not None]
        arms[arm] = {
            "n_episodes": len(eps),
            "reward_mean": round(sum(rewards) / len(rewards), 4) if rewards else None,
            "db_match_rate": round(sum(1 for d in db if d) / len(db), 4) if db else None,
            "contract_satisfied_rate": round(sum(1 for c in contract_ok if c) / len(contract_ok), 4)
            if contract_ok
            else None,
            "reward_before_repair_mean": None,
        }
        if arm == "repair":
            pre = [e["reward_before_repair"] for e in eps if e.get("reward_before_repair") is not None]
            arms[arm]["reward_before_repair_mean"] = round(sum(pre) / len(pre), 4) if pre else None
            arms[arm]["repair_attempts"] = sum(1 for e in eps if e.get("repair_attempted"))
            arms[arm]["repair_successes"] = sum(1 for e in eps if e.get("repair_succeeded"))
    paired_deltas = []
    by_key = {(e.get("task_id"), e.get("arm")): e for e in episodes if _eligible(e)}
    for (task_id, arm), ep in by_key.items():
        if arm != "repair":
            continue
        ctl = by_key.get((task_id, "control"))
        if ctl and ep.get("reward") is not None and ctl.get("reward") is not None:
            paired_deltas.append(round(ep["reward"] - ctl["reward"], 4))
    by_code = {}
    for e in episodes:
        by_code[episode_code(e).value] = by_code.get(episode_code(e).value, 0) + 1
    # Pin verification is a flag, not a code change: mismatched episodes keep
    # their code/denominator treatment but are counted here so they are
    # never silently presented as verified-pinned runs.
    pin_mismatch_count = sum(1 for e in episodes if e.get("pin_mismatch"))
    pin_verified_count = sum(1 for e in episodes if e.get("pin_verified") is True)
    pin_unknown_count = sum(1 for e in episodes if e.get("pin_verified") is None)
    for arm in ("control", "repair"):
        arms[arm]["pin_mismatch_count"] = sum(
            1 for e in episodes if e.get("arm") == arm and e.get("pin_mismatch"))
    return {
        "arms": arms,
        "paired_repair_minus_control_deltas": paired_deltas,
        "paired_mean_delta": round(sum(paired_deltas) / len(paired_deltas), 4) if paired_deltas else None,
        "total_cost_usd_estimate": round(sum(float(e.get("cost_usd") or 0.0) for e in episodes), 4),
        "by_code": by_code,
        "n_total_episodes": len(episodes),
        "n_scored_denominator": sum(1 for e in episodes if _eligible(e)),
        "pin_mismatch_count": pin_mismatch_count,
        "pin_verified_count": pin_verified_count,
        "pin_unknown_count": pin_unknown_count,
    }


def _budget_row(task_id: str, arm: str, *, model: str, base_seed: int,
                budget: Budget, exceeded_field: str, reason: str,
                llm_args_agent: dict, llm_args_user: dict, samp_hash: str,
                cfg_hash: str, task_set_hash: str, endpoint: dict) -> dict:
    """A BUDGET_EXCEEDED episode row (harness_lib.Budget fields)."""
    return {
        "task_id": str(task_id),
        "arm": arm,
        "model": model,
        "seed": derived_seed(base_seed, str(task_id), arm, 0),
        "derived_seed": derived_seed(base_seed, str(task_id), arm, 0),
        "base_seed": int(base_seed),
        "trial": 0,
        "code": FailureCode.BUDGET_EXCEEDED.value,
        "oracle": ORACLE_GOLD_DERIVED,
        "config_hash": cfg_hash,
        "sampling_hash": samp_hash,
        "task_set_hash": task_set_hash,
        "llm_args_agent": dict(llm_args_agent),
        "llm_args_user": dict(llm_args_user),
        "endpoint_class": endpoint["endpoint_class"],
        "endpoint": endpoint,
        "provider_pin": llm_args_agent.get("provider_pin", provider_pin_for_model(model)),
        "pin_skipped_reason": llm_args_agent.get("pin_skipped_reason"),
        "pin_verified": None,
        "pin_mismatch": False,
        "pin_mismatch_detail": "budget-stop row; no episode served, pin acceptance unknown",
        "budget": budget.to_dict(),
        "budget_exceeded_field": exceeded_field,
        "budget_stop_reason": reason,
        "termination_reason": "budget_exceeded",
        "reward": None,
        "db_match": None,
        "contract_before": None,
        "error": None,
        "cost_usd": 0.0,
        "wall_seconds": 0.0,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--num-tasks", type=int, default=5, help="tasks to select (hard cap 20)")
    parser.add_argument("--arms", default="control,repair", help="comma list: control,repair")
    parser.add_argument("--model", default=None, help="LiteLLM model, default openrouter/openai/gpt-4o-mini")
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--max-spend", type=float, default=8.0, help="USD cap (default 8)")
    parser.add_argument("--max-repair-steps", type=int, default=8)
    parser.add_argument("--episode-timeout", type=float, default=900)
    parser.add_argument("--task-ids", default=None, help="comma-separated explicit task ids")
    parser.add_argument("--tau2-src", default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--dry-run", action="store_true", help="no LLM calls: imports, task selection, gold diffs only")
    parser.add_argument("--resume", action="store_true", help="skip (task, arm) pairs already in --out with a matching config hash")
    parser.add_argument("--noop-control", action="store_true",
                        help="scripted no-op agent smoke episode on a DB-effect task (no API calls)")
    parser.add_argument("--no-provider-pin", action="store_true",
                        help="disable the OpenRouter provider routing pin in llm_args")
    args = parser.parse_args(argv)

    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    bad = [a for a in arms if a not in ("control", "repair")]
    if bad or not arms:
        parser.error(f"arms must be subset of control,repair; got {args.arms!r}")
    num_tasks = min(args.num_tasks, MAX_TASKS_HARD)
    if args.num_tasks > MAX_TASKS_HARD:
        print(f"note: --num-tasks {args.num_tasks} capped at hard max {MAX_TASKS_HARD}")
    task_ids = [t.strip() for t in args.task_ids.split(",") if t.strip()] if args.task_ids else None
    if task_ids:
        # Dedupe preserving order; explicit ids override --num-tasks and are
        # truncated only at the hard cap (stamped in meta below).
        task_ids = list(dict.fromkeys(task_ids))

    from benchmark.live_repair.tau2_bootstrap import bootstrap, tau2_file

    tau2_src = Path(args.tau2_src) if args.tau2_src else None
    boot = bootstrap(tau2_src)
    model, model_note = resolve_model(args.model, boot.get("key_names_present", []))
    requested_model = args.model or os.environ.get("LIVE_REPAIR_MODEL") or DEFAULT_MODEL
    endpoint = endpoint_info(requested_model, model)
    pin_enabled = not args.no_provider_pin
    llm_args_agent = build_llm_args(model, pin_provider=pin_enabled)
    llm_args_user = build_llm_args(model, pin_provider=pin_enabled)
    samp_hash = sampling_hash(llm_args_agent, llm_args_user)
    print(f"tau2 src: {boot.get('tau2_src')} (exists={boot.get('tau2_src_exists')})")
    print(f"keys present (names only): {boot.get('key_names_present')}")
    print(f"model: {model} ({model_note})  seed={args.seed}  spend cap=${args.max_spend}")
    print(f"endpoint_class={endpoint['endpoint_class']} fallback_from_openrouter="
          f"{endpoint['fallback_from_openrouter']} provider_pin={endpoint['provider_pin']}")

    # --- import tau2 + load tasks (no LLM calls yet) ---
    from tau2.runner.helpers import get_tasks

    print(f"tau2 package: {tau2_file()}")
    all_tasks = get_tasks(task_set_name="airline", task_split_name="base")
    if task_ids:
        chosen, skipped_no_diff = select_tasks(all_tasks, num_tasks, task_ids)
    else:
        chosen, skipped_no_diff = select_tasks(all_tasks, num_tasks, None)
    print(f"selected {len(chosen)} tasks: {[str(t.id) for t in chosen]}")
    print(f"skipped (no gold DB diff, complete list): {skipped_no_diff[:20]}"
          f"{'...' if len(skipped_no_diff) > 20 else ''} (n={len(skipped_no_diff)})")

    chosen_ids = [str(t.id) for t in chosen]
    dropped_task_ids = [t for t in (task_ids or []) if t not in chosen_ids]
    task_ids_truncated = bool(task_ids) and len(chosen_ids) < len(task_ids)
    if task_ids_truncated:
        print(f"WARNING: explicit --task-ids truncated at hard cap "
              f"{MAX_TASKS_HARD}: dropped {dropped_task_ids} "
              f"({len(task_ids)} requested, {len(chosen_ids)} selected)")
    task_set_hash = compute_task_set_hash(chosen_ids)
    task_set_hash_universe = compute_task_set_hash([str(t.id) for t in all_tasks])
    pilot_budget = Budget(max_cost_usd=float(args.max_spend),
                          max_steps=MAX_EPISODES_HARD)
    fingerprint = environment_fingerprint()
    _tau2_version = boot.get("tau2_version") if isinstance(boot.get("tau2_version"), dict) else {}
    _airline_sha = boot.get("airline_file_sha256") or {}
    cfg_hash = compute_config_hash(
        model=model, base_seed=args.seed,
        sampling_hash_value=samp_hash, task_set_hash=task_set_hash,
        extra={
            "budgets": pilot_budget.to_dict(),
            "episode_timeout_s": float(args.episode_timeout),
            "max_repair_steps": int(args.max_repair_steps),
            "spend_cap_usd": float(args.max_spend),
            "tau2_git_commit": _tau2_version.get("git_commit"),
            "tau2_metadata_versions": _tau2_version.get("metadata_versions") or {},
            "airline_file_sha256": _airline_sha,
            "policy_file_sha256": _airline_sha.get("policy.md") if isinstance(_airline_sha, dict) else None,
            "environment_fingerprint": fingerprint,
        })
    meta = {
        "started_at": _now(),
        "domain": "airline",
        "task_split": "base",
        "task_ids": chosen_ids,
        "tasks_total_universe": len(all_tasks),
        "task_set_hash": task_set_hash,
        "task_set_hash_universe": task_set_hash_universe,
        "selection_rule_version": SELECTION_RULE_VERSION,
        "skipped_no_gold_diff_ids": skipped_no_diff,
        "tasks_skipped_no_diff_complete": list(skipped_no_diff),
        "arms": arms,
        "model": model,
        "requested_model": requested_model,
        "model_note": model_note,
        "endpoint_class": endpoint["endpoint_class"],
        "endpoint": endpoint,
        "endpoint_fallback_from_openrouter": endpoint["fallback_from_openrouter"],
        "provider_pin": llm_args_agent.get("provider_pin"),
        "pin_skipped_reason": llm_args_agent.get("pin_skipped_reason"),
        "provider_pinning_attempt": {
            "attempted": llm_args_agent.get("provider_pin") is not None,
            "pin": llm_args_agent.get("provider_pin"),
            "pin_skipped_reason": llm_args_agent.get("pin_skipped_reason"),
            "endpoint_class": endpoint["endpoint_class"],
        },
        "task_ids_truncation": {
            "requested_task_ids": list(task_ids) if task_ids else None,
            "num_tasks_requested": int(args.num_tasks),
            "effective_num_tasks": int(num_tasks),
            "selected_task_ids": chosen_ids,
            "truncated": task_ids_truncated,
            "dropped_task_ids": dropped_task_ids,
            "hard_cap": MAX_TASKS_HARD,
            "note": ("explicit --task-ids override --num-tasks; truncated only "
                     "at the hard cap" if task_ids else None),
        },
        "seed": args.seed,
        "base_seed": args.seed,
        "temperature": 0.0,
        "sampling": {"llm_args_agent": llm_args_agent, "llm_args_user": llm_args_user,
                     "sampling_hash": samp_hash},
        "llm_args_agent": llm_args_agent,
        "llm_args_user": llm_args_user,
        "sampling_hash": samp_hash,
        "config_hash": cfg_hash,
        "budgets": pilot_budget.to_dict(),
        "max_repair_steps": args.max_repair_steps,
        "spend_cap_usd": args.max_spend,
        "hard_caps": {"max_tasks": MAX_TASKS_HARD, "max_episodes": MAX_EPISODES_HARD},
        "bootstrap": boot,
        "tau2_package": tau2_file(),
        "tau2_version": boot.get("tau2_version"),
        "airline_file_sha256": boot.get("airline_file_sha256", {}),
        "policy_file_sha256": (boot.get("airline_file_sha256") or {}).get("policy.md"),
        "fingerprint": fingerprint,
        "environment_fingerprint": fingerprint,
        "git_commit": fingerprint.get("git_commit"),
        "api_key_names_present": boot.get("key_names_present", []),
    }

    episodes: list[dict] = []
    out_path = Path(args.out)
    resume_info = {"resumed": False, "mismatch_count": 0, "retriable_count": 0,
                   "mismatch_keys": [], "retriable_keys": []}
    failure_log: list[str] = []
    if task_ids_truncated:
        failure_log.append(
            f"explicit --task-ids truncated at hard cap {MAX_TASKS_HARD}: "
            f"dropped {dropped_task_ids}")
    if args.resume and out_path.exists():
        try:
            prior = json.loads(out_path.read_text(encoding="utf-8"))
            prior_episodes = prior.get("episodes", [])
            episodes, done_keys, mismatch, retriable = partition_resume(
                prior_episodes, cfg_hash, base_seed=args.seed)
            # Archive dropped episodes BEFORE the first write_out overwrites
            # --out, so a resume with a changed config never irreversibly
            # destroys prior (possibly expensive) results.
            dropped_archive_path = None
            if mismatch or retriable:
                dropped_archive_path = out_path.with_name(
                    out_path.name + ".resume-dropped.json")
                atomic_write_json(dropped_archive_path, {
                    "archived_from": str(out_path),
                    "prior_config_hash": (prior.get("meta") or {}).get("config_hash"),
                    "prior_model": (prior.get("meta") or {}).get("model"),
                    "mismatch_count": len(mismatch),
                    "retriable_count": len(retriable),
                    "mismatch": mismatch,
                    "retriable": retriable,
                })
            resume_info = {
                "resumed": True,
                "prior_count": len(prior_episodes),
                "kept_count": len(episodes),
                "mismatch_count": len(mismatch),
                "retriable_count": len(retriable),
                "mismatch_keys": [list(episode_resume_key(e)) for e in mismatch],
                "retriable_keys": [list(episode_resume_key(e)) for e in retriable],
                "dropped_archive_path":
                    str(dropped_archive_path) if dropped_archive_path else None,
            }
            meta["resume"] = resume_info
            if mismatch:
                msg = (f"resume: dropped {len(mismatch)} episode(s) whose config_hash "
                       f"differs from current config (re-running them): "
                       f"{resume_info['mismatch_keys']}")
                failure_log.append(msg)
                print(msg)
            if retriable:
                msg = (f"resume: {len(retriable)} error/infra/budget episode(s) are "
                       f"retriable and will re-run: {resume_info['retriable_keys']}")
                failure_log.append(msg)
                print(msg)
            print(f"resume: {len(episodes)} kept-done episodes, "
                  f"{len(mismatch)} mismatched, {len(retriable)} retriable")
        except Exception as exc:
            print(f"resume: could not read prior output ({exc}); starting fresh")
            episodes = []
            # Preserve the unreadable prior file before any overwrite.
            try:
                atomic_write_json(out_path.with_name(out_path.name + ".unreadable.json"),
                                  {"unreadable_prior_output":
                                   out_path.read_text(encoding="utf-8", errors="replace"),
                                   "resume_error": f"{type(exc).__name__}: {exc}"})
            except Exception:
                pass
            failure_log.append(f"resume: could not read prior output ({exc}); starting fresh")
    else:
        meta["resume"] = resume_info

    manifest = PilotManifest(
        harness_name="live_repair_pilot",
        harness_version=HARNESS_VERSION,
        model=model,
        provider=endpoint["endpoint_class"],
        endpoint=endpoint["endpoint_class"],
        sampling={"llm_args_agent": llm_args_agent, "llm_args_user": llm_args_user,
                  "sampling_hash": samp_hash, "temperature": 0.0},
        seeds={"base_seed": args.seed},
        budgets=pilot_budget,
        task_set_hash=task_set_hash,
        fingerprint=fingerprint,
        output_path=str(out_path),
    )

    def write_out(status: str, failure_log_: list[str], spent: float) -> None:
        manifest.meta = {**meta, "status": status, "updated_at": _now(),
                         "spent_usd_estimate": round(spent, 4),
                         "failure_log": list(failure_log_)}
        manifest.episodes = list(episodes)
        manifest.pilot_summary = summarize(episodes)
        manifest.flush(out_path)

    if args.noop_control:
        from benchmark.live_repair.repair_runner import run_noop_control

        try:
            record = run_noop_control(chosen[0], base_seed=args.seed) if chosen else None
            if record is None:
                raise ValueError("no tasks selected for noop control")
            episodes.append(record)
            ok = bool(record.get("noop_control_passed"))
            status = "noop-control-passed" if ok else "noop-control-failed"
            write_out(status, failure_log, 0.0)
            print(f"noop-control: task={record['task_id']} satisfied="
                  f"{record['contract_before']['satisfied']} reward={record['reward']} "
                  f"passed={ok}")
            return 0 if ok else 2
        except Exception as exc:  # noqa: BLE001 - clearly gated failure
            msg = f"noop-control gated/failed: {type(exc).__name__}: {exc}"
            failure_log.append(msg)
            write_out("noop-control-failed", failure_log, 0.0)
            print(msg)
            return 2

    if args.dry_run:
        write_out("dry-run (no LLM calls)", failure_log, 0.0)
        print(f"dry-run OK. Wrote {out_path} with {len(chosen)} selected tasks, "
              f"{len(episodes)} episodes.")
        return 0

    from benchmark.live_repair.repair_runner import run_episode

    _, done_keys, _, _ = partition_resume(episodes, cfg_hash, base_seed=args.seed)
    done = set(done_keys)
    spent = sum(float(e.get("cost_usd") or 0.0) for e in episodes)
    last_cost = 0.0
    consecutive_errors = 0
    status = "running"

    for task in chosen:
        for arm in arms:
            done_key = (str(task.id), arm, 0,
                        derived_seed(args.seed, str(task.id), arm, 0))
            if done_key in done:
                print(f"skip done task={task.id} arm={arm}")
                continue
            ep_cap = pilot_budget.exceeded_field(steps=len(episodes))
            if ep_cap is not None:
                status = "stopped: episode cap (40)"
                failure_log.append("episode hard cap reached")
                episodes.append(_budget_row(
                    str(task.id), arm, model=model, base_seed=args.seed,
                    budget=pilot_budget, exceeded_field="max_steps",
                    reason="episode hard cap (40) reached",
                    llm_args_agent=llm_args_agent, llm_args_user=llm_args_user,
                    samp_hash=samp_hash, cfg_hash=cfg_hash,
                    task_set_hash=task_set_hash, endpoint=endpoint))
                break
            over_spend = (
                spent >= args.max_spend
                or (spent > 0 and spent + last_cost > args.max_spend))
            if over_spend:
                status = "stopped: spend cap"
                failure_log.append(
                    f"spend cap ${args.max_spend} reached before task={task.id} arm={arm} "
                    f"(spent estimate ${spent:.4f}, last episode ${last_cost:.4f})"
                )
                episodes.append(_budget_row(
                    str(task.id), arm, model=model, base_seed=args.seed,
                    budget=pilot_budget, exceeded_field="max_cost_usd",
                    reason=f"spend cap ${args.max_spend} reached (spent ${spent:.4f})",
                    llm_args_agent=llm_args_agent, llm_args_user=llm_args_user,
                    samp_hash=samp_hash, cfg_hash=cfg_hash,
                    task_set_hash=task_set_hash, endpoint=endpoint))
                print(f"SPEND CAP: stopping before task={task.id} arm={arm} (spent ${spent:.4f})")
                break
            print(f"[{len(episodes)+1}] task={task.id} arm={arm} ...", flush=True)
            t0 = time.time()
            record = None
            try:
                record = run_episode(
                    task, arm, model,
                    base_seed=args.seed,
                    trial=0,
                    task_set_hash=task_set_hash,
                    config_hash=cfg_hash,
                    pin_provider=pin_enabled,
                    max_repair_steps=args.max_repair_steps,
                    timeout_s=args.episode_timeout,
                    budget=Budget(max_wall_s=float(args.episode_timeout),
                                  max_cost_usd=float(args.max_spend)),
                )
                record["wall_seconds"] = round(time.time() - t0, 1)
                episodes.append(record)
                if episode_code(record) is FailureCode.INFRA_ERROR:
                    consecutive_errors += 1
                else:
                    done.add(done_key)
                    consecutive_errors = 0
                last_cost = float(record.get("cost_usd") or 0.0)
                spent += last_cost
                print(
                    f"    code={record.get('code')} reward={record.get('reward')} "
                    f"db_match={record.get('db_match')} "
                    f"contract_before={(record.get('contract_before') or {}).get('satisfied')} "
                    f"repair_attempted={record.get('repair_attempted')} "
                    f"repair_succeeded={record.get('repair_succeeded')} "
                    f"cost=${record.get('cost_usd')} ({record.get('cost_source_total')}) "
                    f"cumulative=${spent:.4f}"
                )
                if record.get("error"):
                    failure_log.append(
                        f"task={task.id} arm={arm}: error: {record['error']}")
            except Exception as exc:  # noqa: BLE001 - record as infra, don't fabricate
                consecutive_errors += 1
                msg = f"task={task.id} arm={arm}: {type(exc).__name__}: {exc}"
                failure_log.append(msg)
                episodes.append({
                    "task_id": str(task.id), "arm": arm, "model": model,
                    "seed": derived_seed(args.seed, str(task.id), arm, 0),
                    "derived_seed": derived_seed(args.seed, str(task.id), arm, 0),
                    "base_seed": int(args.seed), "trial": 0,
                    "code": FailureCode.INFRA_ERROR.value,
                    "oracle": ORACLE_GOLD_DERIVED,
                    "config_hash": cfg_hash, "sampling_hash": samp_hash,
                    "task_set_hash": task_set_hash,
                    "llm_args_agent": dict(llm_args_agent),
                    "llm_args_user": dict(llm_args_user),
                    "endpoint_class": endpoint["endpoint_class"],
                    "endpoint": endpoint,
                    "provider_pin": llm_args_agent.get("provider_pin"),
                    "pin_skipped_reason": llm_args_agent.get("pin_skipped_reason"),
                    "pin_verified": None,
                    "pin_mismatch": False,
                    "pin_mismatch_detail": "episode raised before serving; pin acceptance unknown",
                    "budget": pilot_budget.to_dict(),
                    "error": msg, "wall_seconds": round(time.time() - t0, 1),
                    "cost_usd": 0.0, "reward": None, "db_match": None,
                    "contract_before": None,
                })
                print(f"    ERROR {msg}")
            write_out("running (episode error recorded)" if consecutive_errors else "running",
                      failure_log, spent)
            if consecutive_errors >= 3:
                status = "setup_failed: 3 consecutive episode errors"
                print("STOP: 3 consecutive errors -- treating as setup failure.")
                break
        write_out(status if status != "running" else "running", failure_log, spent)
        if status != "running":
            break

    if status == "running":
        status = "complete"
    write_out(status, failure_log, spent)
    summary = summarize(episodes)
    print(json.dumps({"status": status, "summary": summary}, indent=2, default=str))
    print(f"wrote {out_path} ({len(episodes)} episodes, spent estimate ${spent:.4f})")
    return 0 if not status.startswith("setup_failed") else 2


if __name__ == "__main__":
    sys.exit(main())
