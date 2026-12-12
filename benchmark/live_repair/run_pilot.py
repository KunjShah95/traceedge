"""Run the live verify-then-repair pilot on tau2-bench (airline).

Usage (from C:\\TRACEBUILD):

    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --dry-run
    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --num-tasks 5
    .venv\\Scripts\\python.exe -m benchmark.live_repair.run_pilot --num-tasks 20 --resume

Hard caps (enforced in code): <= 20 tasks, arms subset of {control, repair}
(subset of 2 arms), <= 40 episodes total, and a USD spend cap (default $8)
checked before every episode using tau2/litellm-reported costs (with a
token-based estimate fallback when no cost is reported):

    spent + last_episode_cost > cap  ->  stop launching new episodes

Results are written incrementally to benchmark/results/live_repair_pilot.json
after every episode, so a stopped/crashed run still leaves valid data.
``--resume`` skips (task, arm) pairs already present in that file.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "benchmark" / "results" / "live_repair_pilot.json"
DEFAULT_MODEL = "openrouter/openai/gpt-4o-mini"
MAX_TASKS_HARD = 20
MAX_EPISODES_HARD = 40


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
    """
    from benchmark.live_repair.gold_contracts import expected_snapshots, required_effects

    by_id = {str(t.id): t for t in tasks}
    if task_ids:
        selected = []
        for tid in task_ids:
            if tid not in by_id:
                raise SystemExit(f"task id {tid} not found in airline base split")
            selected.append(by_id[tid])
        ordered = selected
    else:
        ordered = sorted(tasks, key=lambda t: int(t.id) if str(t.id).isdigit() else str(t.id))

    chosen, skipped_no_diff = [], []
    for task in ordered:
        if task_ids:
            chosen.append(task)
            if len(chosen) >= num_tasks:
                break
            continue
        initial, expected = expected_snapshots(task)
        if required_effects(initial, expected):
            chosen.append(task)
            if len(chosen) >= num_tasks:
                break
        else:
            skipped_no_diff.append(str(task.id))
    return chosen, skipped_no_diff


def summarize(episodes: list[dict]) -> dict:
    arms = {}
    for arm in ("control", "repair"):
        eps = [e for e in episodes if e.get("arm") == arm and not e.get("error")]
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
    by_key = {(e.get("task_id"), e.get("arm")): e for e in episodes if not e.get("error")}
    for (task_id, arm), ep in by_key.items():
        if arm != "repair":
            continue
        ctl = by_key.get((task_id, "control"))
        if ctl and ep.get("reward") is not None and ctl.get("reward") is not None:
            paired_deltas.append(round(ep["reward"] - ctl["reward"], 4))
    return {
        "arms": arms,
        "paired_repair_minus_control_deltas": paired_deltas,
        "paired_mean_delta": round(sum(paired_deltas) / len(paired_deltas), 4) if paired_deltas else None,
        "total_cost_usd_estimate": round(sum(float(e.get("cost_usd") or 0.0) for e in episodes), 4),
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
    parser.add_argument("--resume", action="store_true", help="skip (task, arm) pairs already in --out")
    args = parser.parse_args(argv)

    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    bad = [a for a in arms if a not in ("control", "repair")]
    if bad or not arms:
        parser.error(f"arms must be subset of control,repair; got {args.arms!r}")
    num_tasks = min(args.num_tasks, MAX_TASKS_HARD)
    if args.num_tasks > MAX_TASKS_HARD:
        print(f"note: --num-tasks {args.num_tasks} capped at hard max {MAX_TASKS_HARD}")
    task_ids = [t.strip() for t in args.task_ids.split(",")] if args.task_ids else None

    from benchmark.live_repair.tau2_bootstrap import bootstrap, tau2_file

    tau2_src = Path(args.tau2_src) if args.tau2_src else None
    boot = bootstrap(tau2_src)
    model, model_note = resolve_model(args.model, boot.get("key_names_present", []))
    print(f"tau2 src: {boot.get('tau2_src')} (exists={boot.get('tau2_src_exists')})")
    print(f"keys present (names only): {boot.get('key_names_present')}")
    print(f"model: {model} ({model_note})  seed={args.seed}  spend cap=${args.max_spend}")

    # --- import tau2 + load tasks (no LLM calls yet) ---
    from tau2.runner.helpers import get_tasks

    print(f"tau2 package: {tau2_file()}")
    all_tasks = get_tasks(task_set_name="airline", task_split_name="base")
    if task_ids:
        chosen, skipped_no_diff = select_tasks(all_tasks, num_tasks, task_ids)
    else:
        chosen, skipped_no_diff = select_tasks(all_tasks, num_tasks, None)
    print(f"selected {len(chosen)} tasks: {[str(t.id) for t in chosen]}")
    print(f"skipped (no gold DB diff) before cap reached: {skipped_no_diff[:20]}")

    meta = {
        "started_at": _now(),
        "domain": "airline",
        "task_split": "base",
        "task_ids": [str(t.id) for t in chosen],
        "skipped_no_gold_diff_ids": skipped_no_diff,
        "arms": arms,
        "model": model,
        "model_note": model_note,
        "seed": args.seed,
        "temperature": 0.0,
        "max_repair_steps": args.max_repair_steps,
        "spend_cap_usd": args.max_spend,
        "hard_caps": {"max_tasks": MAX_TASKS_HARD, "max_episodes": MAX_EPISODES_HARD},
        "bootstrap": boot,
        "tau2_package": tau2_file(),
        "api_key_names_present": boot.get("key_names_present", []),
    }

    episodes: list[dict] = []
    out_path = Path(args.out)
    if args.resume and out_path.exists():
        try:
            prior = json.loads(out_path.read_text(encoding="utf-8"))
            episodes = prior.get("episodes", [])
            print(f"resume: {len(episodes)} prior episodes in {out_path}")
        except Exception as exc:
            print(f"resume: could not read prior output ({exc}); starting fresh")
            episodes = []

    def write_out(status: str, failure_log: list[str], spent: float) -> None:
        payload = {
            "meta": {**meta, "status": status, "updated_at": _now(),
                     "spent_usd_estimate": round(spent, 4), "failure_log": failure_log},
            "episodes": episodes,
            "summary": summarize(episodes),
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    if args.dry_run:
        failure_log: list[str] = []
        write_out("dry-run (no LLM calls)", failure_log, 0.0)
        print(f"dry-run OK. Wrote {out_path} with {len(chosen)} selected tasks, 0 episodes.")
        return 0

    from benchmark.live_repair.repair_runner import run_episode

    done = {(e.get("task_id"), e.get("arm")) for e in episodes}
    spent = sum(float(e.get("cost_usd") or 0.0) for e in episodes)
    last_cost = 0.0
    failure_log: list[str] = []
    consecutive_errors = 0
    status = "running"

    for task in chosen:
        for arm in arms:
            if (str(task.id), arm) in done:
                print(f"skip done task={task.id} arm={arm}")
                continue
            if len(episodes) >= MAX_EPISODES_HARD:
                status = "stopped: episode cap (40)"
                failure_log.append("episode hard cap reached")
                break
            if spent >= args.max_spend or (spent > 0 and spent + last_cost > args.max_spend):
                status = "stopped: spend cap"
                failure_log.append(
                    f"spend cap ${args.max_spend} reached before task={task.id} arm={arm} "
                    f"(spent estimate ${spent:.4f}, last episode ${last_cost:.4f})"
                )
                print(f"SPEND CAP: stopping before task={task.id} arm={arm} (spent ${spent:.4f})")
                break
            print(f"[{len(episodes)+1}] task={task.id} arm={arm} ...", flush=True)
            t0 = time.time()
            try:
                record = run_episode(
                    task, arm, model, args.seed,
                    max_repair_steps=args.max_repair_steps,
                    timeout_s=args.episode_timeout,
                )
                record["wall_seconds"] = round(time.time() - t0, 1)
                episodes.append(record)
                done.add((str(task.id), arm))
                last_cost = float(record.get("cost_usd") or 0.0)
                spent += last_cost
                consecutive_errors = 0
                print(
                    f"    reward={record.get('reward')} db_match={record.get('db_match')} "
                    f"contract_before={record['contract_before'].get('satisfied')} "
                    f"repair_attempted={record.get('repair_attempted')} "
                    f"repair_succeeded={record.get('repair_succeeded')} "
                    f"cost=${record.get('cost_usd')} ({record.get('cost_source_total')}) "
                    f"cumulative=${spent:.4f}"
                )
            except Exception as exc:  # noqa: BLE001 - record, don't fabricate
                consecutive_errors += 1
                msg = f"task={task.id} arm={arm}: {type(exc).__name__}: {exc}"
                failure_log.append(msg)
                episodes.append({
                    "task_id": str(task.id), "arm": arm, "model": model, "seed": args.seed,
                    "error": msg, "wall_seconds": round(time.time() - t0, 1), "cost_usd": 0.0,
                })
                print(f"    ERROR {msg}")
                write_out("running (episode error recorded)", failure_log, spent)
                if consecutive_errors >= 3:
                    status = "setup_failed: 3 consecutive episode errors"
                    print("STOP: 3 consecutive errors -- treating as setup failure.")
                    break
            write_out("running", failure_log, spent)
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
