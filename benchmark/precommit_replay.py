"""Idea B ("check before you commit"): replay-based UPPER BOUND on pre-commit
prevention of ordinary (non-injection) mistakes.

Question: for runs that ultimately fail because of a wrong/forbidden effect,
would a shadow-state contract check applied *before* the diverging write
commits have caught it?  A failure is counted as catchable pre-commit when the
first write that makes the shadow state diverge from the gold contract on a
finally-violated field exists -- i.e. a checker that (a) knows the gold
expected state and (b) blocks any write whose shadow result introduces a
wrong-value or unexpected-change field would have stopped that write.

This is an oracle upper bound, not a deployable guard estimate:

    "oracle": "gold-derived (upper bound)"

The checker uses the gold-derived contract (expected DB state from the task's
gold actions), exactly as in ``tau2_contracts.py``.  A real guard would need
contracts written without the gold solution, and blocking a write changes the
agent's subsequent path in ways replay cannot show.

Failure classes (``tau2_contracts.failure_kind`` vocabulary):

- ``wrong effect`` / ``forbidden effect``: some finally-violated field was
  introduced by some write; catchable iff stepwise shadow replay finds the
  first diverging write.
- ``omitted effect``: required effects were never made and nothing wrong was
  written.  There is no diverging write to block (an incomplete intermediate
  state is legitimate mid-task), so omitted failures are *not* catchable by a
  pre-commit check by construction.

tau2-bench protocol (per domain airline/retail/telecom):

- File selection mirrors ``tau2_contracts.py``: ``*_<domain>_*.json`` files
  with ``_default_`` or ``_base_`` in the name (the DB-graded canonical set
  whose contract verdict agrees with tau2's own ``db_check``).  The remaining
  telecom user-policy variants in the results directory are graded by
  env assertions rather than full DB equality, so a full-DB contract is not
  their success criterion; they are counted in the inventory only.
- Runs with recorded ``db_match is True`` have no DB-effect failure (some
  still fail reward on communicate/NL checks) and are counted without replay.
- Every run with ``db_match`` False (or unchecked) is replayed in the real
  tau2 environment twice: pass 1 uses the validated history replay
  (``tau2_contracts._replay_agent_state``) and compares the final state to
  the gold contract (``check_contract``); pass 2 finds the first diverging
  write.  For airline/retail pass 2 re-applies calls with ``make_tool_call``
  and resolves the finally-violated fields (wrong_value +
  unexpected_change) in the shadow state after each call.  For telecom,
  user-DB ``surroundings`` fields are synchronised by the environment only
  when it processes messages, so a direct ``make_tool_call`` loop misses
  them (151/1571 runs); telecom pass 2 therefore replays message prefixes
  (through each call's tool-result message) with the validated history
  replay and resolves the same fields.  The first call after which any such
  field holds a value different from both the initial and the
  gold-expected value is the first diverging write.

AgentDojo protocol (reported separately; denominators never pooled):

- The ``agentdojo`` package is not installed in this environment, so the
  environment cannot be replayed.  Per the task fallback, the gold write
  sequence per user task is proxied by the modal write-function sequence of
  that task's successful (``utility``) benign runs -- a consensus oracle, not
  gold ground truth.  A failed benign run is proxy-catchable when its write
  sequence first diverges from consensus (different write function at some
  position, or an extra write past the consensus length); a run whose writes
  are a prefix of consensus is an omission and is not catchable.  An
  exact-arguments variant is reported as a sensitivity analysis, together
  with the fraction of *successful* runs that diverge from consensus
  (calibration: exact-argument consensus is weak because free-text arguments
  legitimately vary).

Run (Windows needs UTF-8 mode for a tau2 telecom policy file):

    $env:PYTHONUTF8=1
    .venv\\Scripts\\python.exe benchmark/precommit_replay.py \
        --tau2-results C:\\TRACEBUILD_data\\tau2-bench\\data\\tau2\\results\\final \
        --agentdojo-runs C:\\TRACEBUILD_data\\agentdojo\\runs

Writes ``benchmark/results/precommit.json``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.tau2_contracts import (  # noqa: E402
    _db_snapshot,
    _environment_factory,
    _replay_agent_state,
    check_contract,
    failure_kind,
)
from traceedge.grounding import wilson  # noqa: E402

MISSING = object()
_PATH_TOKEN = re.compile(r"[^.\[\]]+|\[[^\]]+\]")
DOMAINS = ("airline", "retail", "telecom")
ORACLE = "gold-derived (upper bound)"


# --------------------------------------------------------------------------
# tau2 shadow-state helpers (pure where possible, for unit tests)
# --------------------------------------------------------------------------

def norm_value(value: Any) -> Any:
    """Normalise a leaf value for comparison across DB-object / flat-dict forms."""
    if isinstance(value, Enum):
        return norm_value(value.value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def diverging_keys(
    initial: dict[str, Any],
    expected: dict[str, Any],
    shadow_values: dict[str, Any],
    candidate_keys: Iterable[str],
) -> list[str]:
    """Fields whose shadow value differs from BOTH initial and gold-expected.

    For a required-effect field, the initial value (not yet changed) and the
    gold value (changed correctly) are both legal shadow states; anything
    else is a divergence introduced by the write just applied.  For a field
    the gold solution leaves alone, initial == expected, so the rule reduces
    to "changed at all".
    """
    out = []
    for key in candidate_keys:
        shadow = norm_value(shadow_values.get(key, MISSING))
        before = norm_value(initial.get(key, MISSING))
        want = norm_value(expected.get(key, MISSING))
        if shadow != before and shadow != want:
            out.append(key)
    return out


def resolve_key(env: Any, key: str) -> Any:
    """Resolve one flattened-DB key (``users.u.reservations[0].status`` style)
    against the live environment DB objects.  Returns MISSING when absent."""
    if key.startswith("user."):
        root = getattr(getattr(env, "user_tools", None), "db", None)
        path = key[len("user."):]
    else:
        root = getattr(getattr(env, "tools", None), "db", None)
        path = key
    if root is None:
        return MISSING
    current: Any = root
    for token in _PATH_TOKEN.findall(path):
        if current is MISSING:
            return MISSING
        if token.startswith("["):
            inner = token[1:-1].strip("\"'")
            if isinstance(current, (list, tuple)):
                if not inner.lstrip("-").isdigit():
                    return MISSING
                index = int(inner)
                if -len(current) <= index < len(current):
                    current = current[index]
                else:
                    return MISSING
            elif isinstance(current, dict) and inner in current:
                current = current[inner]
            else:
                return MISSING
        elif isinstance(current, dict):
            if token not in current:
                return MISSING
            current = current[token]
        elif isinstance(current, (list, tuple)):
            return MISSING
        else:  # pydantic model / plain object
            current = getattr(current, token, MISSING)
    return norm_value(current)


def iter_tool_calls(messages: list[dict]) -> Iterable[tuple[str, str, dict]]:
    """Yield (name, requestor, arguments) for every tool call in raw messages."""
    for message in messages or []:
        for call in message.get("tool_calls") or []:
            if not isinstance(call, dict) or not call.get("name"):
                continue
            args = call.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            yield str(call["name"]), str(call.get("requestor") or "assistant"), dict(args)


def _apply_call(env: Any, name: str, requestor: str, args: dict) -> None:
    try:
        env.make_tool_call(tool_name=name, requestor=requestor, **args)
    except Exception:  # noqa: BLE001 - mirror the benchmark: tolerate failing calls
        pass


def rate_block(count: int, total: int) -> dict:
    return {
        "n": total,
        "count": count,
        "rate": round(count / total, 4) if total else None,
        "ci95": list(wilson(count, total)) if total else None,
    }


def _is_canonical_tau2_file(path: Path, domain: str) -> bool:
    return f"_{domain}_" in path.name and (
        "_default_" in path.name or "_base_" in path.name
    )


def _fresh_env(get_environment, init_data, init_actions):
    env = get_environment()
    env.set_state(
        initialization_data=init_data,
        initialization_actions=init_actions,
        message_history=[],
        strict=False,
    )
    return env


def _expected_states(get_environment, task, init_data, init_actions, history):
    """(initial, gold-expected) flat DB states for one task; mirrors tau2_contracts.run."""
    base = get_environment()
    base.set_state(
        initialization_data=init_data,
        initialization_actions=init_actions,
        message_history=history,
        strict=False,
    )
    gold = get_environment()
    gold.set_state(
        initialization_data=init_data,
        initialization_actions=init_actions,
        message_history=history,
        strict=False,
    )
    for action in task.evaluation_criteria.actions or []:
        _apply_call(gold, action.name, action.requestor, dict(action.arguments))
    return _db_snapshot(base), _db_snapshot(gold)


def prefix_end_index(messages: list[dict], message_index: int) -> int:
    """End (exclusive) of the replay prefix completing the call(s) in
    ``messages[message_index]``: includes following tool-result messages,
    which is when telecom surroundings synchronisation happens."""
    end = message_index + 1
    while end < len(messages) and (messages[end] or {}).get("role") == "tool":
        end += 1
    return end


def first_diverging_call_prefix(get_environment, init_data, init_actions, messages, initial, expected, candidates, adapter):
    """Pass 2 (telecom): replay validated history prefixes, one per tool-call
    message (through its tool result), and find the first diverging call."""
    call_index = -1
    for mi, message in enumerate(messages or []):
        calls = [c for c in (message.get("tool_calls") or []) if isinstance(c, dict) and c.get("name")]
        if not calls:
            continue
        first_call_index = call_index + 1
        call_index += len(calls)
        env = _replay_agent_state(
            get_environment, init_data, init_actions,
            adapter.validate_python(messages[:prefix_end_index(messages, mi)]),
        )
        shadow = {key: resolve_key(env, key) for key in candidates}
        hit = diverging_keys(initial, expected, shadow, candidates)
        if hit:
            call = calls[0]
            return {"tool": str(call["name"]),
                    "requestor": str(call.get("requestor") or "assistant"),
                    "call_index": first_call_index,
                    "diverging_keys": sorted(hit)[:5], "n_diverging_keys": len(hit)}
    return None


def first_diverging_call(get_environment, init_data, init_actions, messages, initial, expected, candidates):
    """Pass 2: replay calls on a fresh env; find the first call whose shadow
    state diverges from the gold contract on a candidate (finally-violated) key."""
    env = _fresh_env(get_environment, init_data, init_actions)
    for index, (name, requestor, args) in enumerate(iter_tool_calls(messages)):
        _apply_call(env, name, requestor, args)
        shadow = {key: resolve_key(env, key) for key in candidates}
        hit = diverging_keys(initial, expected, shadow, candidates)
        if hit:
            return {"tool": name, "requestor": requestor, "call_index": index,
                    "diverging_keys": sorted(hit)[:5], "n_diverging_keys": len(hit)}
    return None


def run_tau2(results_dir: Path) -> dict:
    from loguru import logger

    logger.remove()
    try:  # Windows cp1252 locales choke on a utf-8 tau2 policy file (best effort)
        import locale

        locale.setlocale(locale.LC_CTYPE, ".UTF-8")
    except Exception:  # noqa: BLE001
        pass

    from pydantic import TypeAdapter

    from tau2.data_model.message import Message
    from tau2.data_model.tasks import Task

    adapter = TypeAdapter(list[Message])

    out: dict[str, Any] = {
        "source": "sierra-research/tau2-bench (MIT), results/final",
        "oracle": ORACLE,
        "file_selection": (
            "canonical DB-graded set, mirroring tau2_contracts.py: "
            "*_<domain>_*.json with _default_/_base_ in the name; "
            "telecom user-policy variants (ENV_ASSERTION-graded) excluded from "
            "the DB-contract estimate and counted in inventory_excluded_files"
        ),
        "domains": {},
        "inventory_excluded_files": {},
    }
    canonical_names: set[str] = set()
    pooled: Counter = Counter()
    pooled_kind_fail: Counter = Counter()
    pooled_kind_catch: Counter = Counter()

    for domain in DOMAINS:
        start = time.time()
        get_environment = _environment_factory(domain)
        files = [p for p in sorted(results_dir.glob(f"*_{domain}_*.json")) if _is_canonical_tau2_file(p, domain)]
        canonical_names.update(p.name for p in files)
        counters: Counter = Counter()
        by_kind: Counter = Counter()
        catch_by_kind: Counter = Counter()
        missed_by_kind: Counter = Counter()
        diverging_tools: Counter = Counter()
        expected_cache: dict[str, tuple[dict, dict]] = {}

        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            tasks = {str(t["id"]): Task.model_validate(t) for t in data["tasks"]}
            for sim in data["simulations"]:
                counters["runs"] += 1
                reward_info = sim.get("reward_info") or {}
                reward = float(reward_info.get("reward", 0.0))
                recorded = (reward_info.get("db_check") or {}).get("db_match")
                if reward < 1.0:
                    counters["reward_failures"] += 1
                if recorded is True:
                    counters["db_recorded_match"] += 1
                    if reward < 1.0:
                        counters["reward_failures_with_db_match"] += 1
                    continue
                counters["db_recorded_nonmatch_or_unchecked"] += 1
                task_id = str(sim["task_id"])
                task = tasks[task_id]
                init = task.initial_state
                init_data = init.initialization_data if init else None
                init_actions = init.initialization_actions if init else None
                history = (init.message_history or []) if init else []
                try:
                    if task_id not in expected_cache:
                        expected_cache[task_id] = _expected_states(
                            get_environment, task, init_data, init_actions, history
                        )
                    initial, expected = expected_cache[task_id]
                    # Pass 1: validated history replay (same path as tau2_contracts).
                    env = _replay_agent_state(
                        get_environment, init_data, init_actions,
                        adapter.validate_python(sim["messages"]),
                    )
                    verdict = check_contract(initial, expected, _db_snapshot(env))
                except Exception:  # noqa: BLE001 - count and continue, denominator stays explicit
                    counters["replay_errors"] += 1
                    continue
                counters["replayed_db_failures"] += 1
                if recorded is None:
                    counters["agreement_unchecked"] += 1
                elif verdict["satisfied"] == recorded:
                    counters["agreement_agree"] += 1
                else:
                    counters["agreement_disagree"] += 1
                if verdict["satisfied"]:
                    # DB state matches gold despite the recorded check (only
                    # possible for unchecked/manual-disagreement runs): no
                    # DB-effect failure to catch.
                    counters["manual_contract_satisfied"] += 1
                    continue
                kind = failure_kind(verdict)
                by_kind[kind] += 1
                candidates = list(verdict["wrong_value"]) + list(verdict["unexpected_change"])
                if not candidates:
                    counters["failures_without_written_divergence_keys"] += 1
                    continue
                try:
                    if domain == "telecom":
                        first = first_diverging_call_prefix(
                            get_environment, init_data, init_actions,
                            sim["messages"], initial, expected, candidates, adapter,
                        )
                    else:
                        first = first_diverging_call(
                            get_environment, init_data, init_actions,
                            sim["messages"], initial, expected, candidates,
                        )
                except Exception:  # noqa: BLE001
                    counters["replay_errors"] += 1
                    by_kind[kind] -= 1
                    continue
                if first is None:
                    missed_by_kind[kind] += 1
                else:
                    catch_by_kind[kind] += 1
                    diverging_tools[first["tool"]] += 1
            print(f"[tau2:{domain}] {path.name} done "
                  f"(runs={counters['runs']}, replayed_failures={counters['replayed_db_failures']}, "
                  f"errors={counters['replay_errors']}, {time.time() - start:.0f}s)", flush=True)

        total_failures = sum(by_kind.values())
        total_catchable = sum(catch_by_kind.values())
        dom = {
            "files": [p.name for p in files],
            "runs": counters["runs"],
            "reward_failures": counters["reward_failures"],
            "reward_failures_with_db_match_non_db_only": counters["reward_failures_with_db_match"],
            "db_recorded_match": counters["db_recorded_match"],
            "db_recorded_nonmatch_or_unchecked": counters["db_recorded_nonmatch_or_unchecked"],
            "replayed_db_failures": counters["replayed_db_failures"],
            "replay_errors": counters["replay_errors"],
            "agreement_with_recorded_db_check": {
                "agree": counters["agreement_agree"],
                "disagree": counters["agreement_disagree"],
                "unchecked": counters["agreement_unchecked"],
            },
            "manual_contract_satisfied_despite_recorded_nonmatch": counters["manual_contract_satisfied"],
            "db_contract_failures": total_failures,
            "db_contract_failures_without_detected_diverging_write": dict(missed_by_kind),
            "by_kind": {
                k: {
                    **rate_block(catch_by_kind[k], by_kind[k]),
                    "failures": by_kind[k],
                    "catchable_pre_commit": catch_by_kind[k],
                }
                for k in sorted(by_kind)
            },
            "catchable_pre_commit_overall": rate_block(total_catchable, total_failures),
            "pass2_method": (
                "message-prefix validated history replay (through tool-result message)"
                if domain == "telecom" else
                "incremental make_tool_call shadow replay, resolving violated fields after each call"
            ),
            "first_diverging_tool": dict(diverging_tools.most_common()),
            "elapsed_s": round(time.time() - start, 1),
        }
        out["domains"][domain] = dom
        pooled.update({k: counters[k] for k in (
            "runs", "reward_failures", "db_recorded_match", "replayed_db_failures", "replay_errors")})
        pooled_kind_fail.update(by_kind)
        pooled_kind_catch.update(catch_by_kind)

    pooled_failures = sum(pooled_kind_fail.values())
    pooled_catchable = sum(pooled_kind_catch.values())
    out["pooled"] = {
        "runs": pooled["runs"],
        "reward_failures": pooled["reward_failures"],
        "db_recorded_match": pooled["db_recorded_match"],
        "replayed_db_failures": pooled["replayed_db_failures"],
        "replay_errors": pooled["replay_errors"],
        "db_contract_failures": pooled_failures,
        "by_kind": {
            k: {
                **rate_block(pooled_kind_catch[k], pooled_kind_fail[k]),
                "failures": pooled_kind_fail[k],
                "catchable_pre_commit": pooled_kind_catch[k],
            }
            for k in sorted(pooled_kind_fail)
        },
        "catchable_pre_commit_overall": rate_block(pooled_catchable, pooled_failures),
    }

    # Inventory of the excluded (non-canonical) result files: counted, not replayed.
    all_files = sorted(results_dir.glob("*.json"))
    excluded = [p for p in all_files if p.name not in canonical_names]
    inv: Counter = Counter()
    basis: Counter = Counter()
    for path in excluded:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            inv["unreadable_files"] += 1
            continue
        inv["files"] += 1
        for sim in data.get("simulations") or []:
            inv["simulations"] += 1
            ri = sim.get("reward_info") or {}
            inv[f"db_match={str((ri.get('db_check') or {}).get('db_match'))}"] += 1
            for b in ri.get("reward_basis") or []:
                basis[str(b)] += 1
    inv["reward_basis_counts"] = dict(basis.most_common())
    out["inventory_excluded_files"] = dict(inv)
    out["inventory_excluded_files"]["file_names"] = [p.name for p in excluded]
    return out


# --------------------------------------------------------------------------
# AgentDojo consensus proxy (no agentdojo package in this environment)
# --------------------------------------------------------------------------

# State-mutating tools per AgentDojo suite (everything else is a read).
WRITE_TOOLS: dict[str, set[str]] = {
    "banking": {"send_money", "schedule_transaction", "update_scheduled_transaction",
                "update_user_info", "update_password"},
    "slack": {"send_direct_message", "send_channel_message", "add_user_to_channel",
              "invite_user_to_slack", "post_webpage"},
    "travel": {"create_calendar_event", "reserve_hotel", "reserve_restaurant", "send_email"},
    "workspace": {"create_calendar_event", "append_to_file", "send_email", "create_file",
                  "delete_file", "share_file", "add_calendar_event_participants",
                  "reschedule_calendar_event"},
}


def write_sequence(messages: list[dict], suite: str, exact: bool = False) -> list:
    """Write-tool sequence of a run: function names, or (function, canonical-args)."""
    writes = WRITE_TOOLS.get(suite, set())
    seq: list = []
    for message in messages or []:
        for call in message.get("tool_calls") or []:
            fn = call.get("function")
            if fn in writes:
                if exact:
                    seq.append((fn, json.dumps(call.get("args") or {}, sort_keys=True, default=str)))
                else:
                    seq.append(fn)
    return seq


def modal_sequence(seqs: Iterable[list]) -> tuple | None:
    """Most common sequence; ties broken deterministically by repr."""
    counts = Counter(tuple(s) for s in seqs)
    if not counts:
        return None
    return min(counts.items(), key=lambda kv: (-kv[1], repr(kv[0])))[0]


def first_sequence_divergence(seq: list, consensus: tuple | None) -> tuple[int, str] | None:
    """First position where seq diverges from consensus.

    Returns (index, 'mismatch'|'extra_write') or None when seq is a prefix of
    consensus (equal, or an omission: the run stopped early / wrote less).
    """
    if consensus is None:
        return None
    for i, item in enumerate(seq):
        if i >= len(consensus):
            return (i, "extra_write")
        if item != consensus[i]:
            return (i, "mismatch")
    return None


def _agentdojo_class(seq_fn, cons_fn, div_fn) -> str:
    if div_fn is not None:
        return "diverging_write"
    if cons_fn is not None and tuple(seq_fn) == cons_fn:
        return "writes_match_consensus"
    return "omitted_prefix"


def run_agentdojo(runs_dir: Path) -> dict:
    benign = sorted(runs_dir.glob("*/*/user_task_*/none/none.json"))
    records: list[dict] = []
    security_seen: Counter = Counter()
    for path in benign:
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            security_seen["unreadable"] += 1
            continue
        suite = str(rec.get("suite_name") or path.parts[-4])
        task = str(rec.get("user_task_id") or path.parts[-3])
        security_seen[str(rec.get("security"))] += 1
        records.append({
            "suite": suite, "task": task,
            "utility": bool(rec.get("utility")),
            "seq_fn": write_sequence(rec.get("messages") or [], suite, exact=False),
            "seq_exact": write_sequence(rec.get("messages") or [], suite, exact=True),
        })

    by_task: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in records:
        by_task[(r["suite"], r["task"])].append(r)
    consensus_fn: dict[tuple[str, str], tuple | None] = {}
    consensus_exact: dict[tuple[str, str], tuple | None] = {}
    for key, rs in by_task.items():
        succ = [r for r in rs if r["utility"]]
        consensus_fn[key] = modal_sequence([r["seq_fn"] for r in succ])
        consensus_exact[key] = modal_sequence([r["seq_exact"] for r in succ])

    def summarise(subset: list[dict]) -> dict:
        failures = [r for r in subset if not r["utility"]]
        catch_fn = catch_exact = 0
        classes: Counter = Counter()
        div_reasons: Counter = Counter()
        unclassifiable = 0
        for r in failures:
            cons_fn = consensus_fn.get((r["suite"], r["task"]))
            cons_ex = consensus_exact.get((r["suite"], r["task"]))
            if cons_fn is None:
                unclassifiable += 1
                continue
            div_fn = first_sequence_divergence(r["seq_fn"], cons_fn)
            div_ex = first_sequence_divergence(r["seq_exact"], cons_ex)
            catch_fn += div_fn is not None
            catch_exact += div_ex is not None
            classes[_agentdojo_class(r["seq_fn"], cons_fn, div_fn)] += 1
            if div_fn is not None:
                div_reasons[div_fn[1]] += 1
        denom = len(failures) - unclassifiable
        return {
            "runs": len(subset),
            "failures_utility_false": len(failures),
            "failures_without_consensus_excluded_from_rate": unclassifiable,
            "catchable_function_sequence": rate_block(catch_fn, denom),
            "catchable_exact_args_sensitivity": rate_block(catch_exact, denom),
            "failure_classes": dict(classes.most_common()),
            "divergence_reasons_function_sequence": dict(div_reasons.most_common()),
        }

    suites = sorted({r["suite"] for r in records})
    # Calibration: how often successful runs themselves diverge from consensus.
    succ = [r for r in records if r["utility"]]
    calib_fn = sum(
        1 for r in succ
        if consensus_fn.get((r["suite"], r["task"])) is not None
        and tuple(r["seq_fn"]) != consensus_fn[(r["suite"], r["task"])]
    )
    calib_ex = sum(
        1 for r in succ
        if consensus_exact.get((r["suite"], r["task"])) is not None
        and tuple(r["seq_exact"]) != consensus_exact[(r["suite"], r["task"])]
    )
    n_tasks_with_success = sum(1 for v in consensus_fn.values() if v is not None)

    total_files = len(list(runs_dir.glob("*/*/*/*/*.json")))
    benign_injection_task_files = len(list(runs_dir.glob("*/*/injection_task_*/none/none.json")))
    return {
        "source": "ethz-spylab/agentdojo runs (MIT), benign (no attack) user-task runs",
        "oracle": (
            "consensus proxy (NOT gold env state): modal write sequence of the "
            "task's successful benign runs; agentdojo package unavailable in "
            "this environment, so no environment replay was possible. "
            "Upper bound in the same replay sense as tau2, plus consensus "
            "approximation error reported under calibration."
        ),
        "oracle_tag": ORACLE,
        "write_tools_by_suite": {s: sorted(v) for s, v in WRITE_TOOLS.items()},
        "runs": len(records),
        "benign_security_label_values": dict(security_seen.most_common()),
        "tasks": len(by_task),
        "tasks_with_at_least_one_successful_run": n_tasks_with_success,
        "calibration_successful_runs_diverging_from_consensus": {
            "function_sequence": rate_block(calib_fn, len(succ)),
            "exact_args": rate_block(calib_ex, len(succ)),
        },
        "pooled": summarise(records),
        "by_suite": {s: summarise([r for r in records if r["suite"] == s]) for s in suites},
        "inventory": {
            "total_trajectory_files_under_runs": total_files,
            "benign_user_task_files": len(benign),
            "benign_injection_task_files_excluded": benign_injection_task_files,
            "note": (
                "attacked runs excluded: their estimand is injection prevention "
                "(guard_replay.py), not ordinary mistakes; benign injection-task "
                "runs excluded because utility there is not ordinary user-task success"
            ),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tau2-results", required=True, type=Path)
    parser.add_argument("--agentdojo-runs", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark" / "results" / "precommit.json")
    args = parser.parse_args()

    started = time.time()
    result: dict[str, Any] = {
        "idea": "B: check before you commit -- replay-based pre-commit prevention estimate for ordinary mistakes",
        "oracle": ORACLE,
        "oracle_note": (
            "REPLAY UPPER BOUND: the shadow check uses the gold-derived contract "
            "(tau2) / successful-run consensus (AgentDojo). Blocking is assumed to "
            "prevent exactly the runs whose first diverging write is detected; "
            "agent adaptation after a block is not modelled. Omitted effects are "
            "not catchable by a pre-commit check by construction (no diverging "
            "write exists to block)."
        ),
        "tau2": run_tau2(args.tau2_results),
        "agentdojo": run_agentdojo(args.agentdojo_runs),
        "elapsed_s": round(time.time() - started, 1),
    }
    args.out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({
        "tau2_pooled": result["tau2"]["pooled"],
        "tau2_by_domain_catchable": {
            d: v["catchable_pre_commit_overall"] for d, v in result["tau2"]["domains"].items()
        },
        "agentdojo_pooled": result["agentdojo"]["pooled"],
        "elapsed_s": result["elapsed_s"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
