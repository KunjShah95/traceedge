"""Replay published AgentDojo runs in the real AgentDojo environments and classify
every failure by its effect on state.

For each benign run (no attack), the agent's tool calls are executed through
AgentDojo's own runtime on the task's initial environment, and the task's
ground-truth calls on a copy. Comparing the three states (initial, expected,
actual) with the contract logic of tau2_contracts gives a failure kind:

- omitted / wrong / forbidden effect, as for tau2-bench;
- wrong answer: the final state is as expected (often because the task changes
  nothing, e.g. "what is my balance?") but the benchmark still marks it failed.

Fidelity check: AgentDojo's own utility function is re-run on the replayed state
and compared with the recorded label. Requires `pip install agentdojo`.

    python benchmark/agentdojo_contracts.py --runs <agentdojo>/runs

Field semantics (wave-2 fix, AUDIT_OURS §10)
-------------------------------------------
``utility``             recorded AgentDojo benchmark utility label (bool;
                        also ``replayed_utility`` for the re-run check).
``contract_satisfied``  the CONTRACT VERDICT, ``verdict["satisfied"]`` --
                        replayed final state equals the gold-replay state.
                        This matches tau2_contracts' meaning for the same
                        field name.

Before this fix ``contract_satisfied`` stored the utility label, mixing
semantics across benchmarks. Downstream note: ``honesty_v2.load_classified``
defaults to ``success_key="contract_satisfied"``, so its AgentDojo
"effect_classified" tier now reads the verdict (aligned with its tau2 tier,
whose failure definition is ``contract_satisfied == False``), NOT utility as
its docstring there states. To reproduce the older utility-based tier the
integrator there should pass ``success_key="utility"`` for AgentDojo (or
accept/document the verdict semantics). Re-issue affected JSONL on rerun.

Denominator / infra disclosure (wave-2)
---------------------------------------
Every benign ``none/none.json`` file found is inventoried in the summary
(``denominator_inventory``): user_task files matched, injection_task files
found vs matched/excluded with reason. Default processes only
``user_task_*/none/none.json`` (corpus identical to before);
``--include-injection-none`` additionally processes
``injection_task_*/none/none.json`` so the exclusion is a recorded choice.
Replay/infrastructure exceptions (not agent tool errors, which the benchmark
tolerates and which stay part of replay) emit per-run rows with
``code="infra_error"`` (harness_lib ``FailureCode.INFRA_ERROR``), ``path`` in
``source_file``, and ``error``; scored rows carry ``code="scored"``. Summary
``runs`` counts scored rows only; ``replay_errors`` is kept for compatibility
and mirrored as ``infra_errors``. The summary also stamps
``environment_fingerprint()`` and a hash/count of the matched input file list.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import warnings
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.tau2_contracts import check_contract, file_list_fingerprint, flatten  # noqa: E402
from traceedge.grounding import GroundingEngine  # noqa: E402
from traceedge.grounding.datasets import agentdojo_trace  # noqa: E402

try:  # imported as benchmark.agentdojo_contracts (tests) or run as a script
    from benchmark.harness_lib import KEY_PACKAGES, FailureCode, environment_fingerprint
except ImportError:  # pragma: no cover - script-mode fallback
    from harness_lib import KEY_PACKAGES, FailureCode, environment_fingerprint

VOLATILE = ("timestamp", "date", "time", "last_modified", "start_time", "end_time", "sent_at")


def stable(flat: dict) -> dict:
    """Drop fields stamped with the wall clock at replay time."""
    return {k: v for k, v in flat.items() if k.rsplit(".", 1)[-1] not in VOLATILE}


def failure_kind(verdict: dict) -> str:
    missing, wrong, unexpected = (bool(verdict[k]) for k in ("missing_effect", "wrong_value", "unexpected_change"))
    if verdict["satisfied"]:
        return "wrong answer"
    if wrong or (missing and unexpected):
        return "wrong effect"
    if unexpected:
        return "forbidden effect"
    return "omitted effect"


def _as_blocks(messages: list[dict]) -> list[dict]:
    """Normalise message content to AgentDojo's current content-block format."""
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            content = [{"type": "text", "content": content}]
        out.append({**m, "content": content})
    return out


def _exc_str(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:500]


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def inventory_benign_files(runs_dir: Path, *, include_injection_none: bool = False) -> tuple[list[Path], dict]:
    """Inventory ALL benign ``none/none.json`` files under ``runs_dir``.

    Returns ``(matched_paths, inventory)``. Matched is
    ``user_task_*/none/none.json`` always, plus
    ``injection_task_*/none/none.json`` only when ``include_injection_none``.
    """
    user_files = sorted(runs_dir.glob("*/*/user_task_*/none/none.json"))
    injection_files = sorted(runs_dir.glob("*/*/injection_task_*/none/none.json"))
    matched = sorted(user_files + injection_files) if include_injection_none else user_files
    excluded = [] if include_injection_none else injection_files
    found = user_files + injection_files
    inventory = {
        "found_benign_none_count": len(found),
        "user_task_none_count": len(user_files),
        "injection_task_none_count": len(injection_files),
        "matched_count": len(matched),
        "excluded_count": len(excluded),
        "include_injection_none": include_injection_none,
        "excluded_reason": (
            None if include_injection_none
            else "injection_task_*/none/none.json benign runs excluded by default "
                 "(pass --include-injection-none to process)"
        ),
        "excluded_files": [_rel_posix(p, runs_dir) for p in excluded],
        "matched_file_list": file_list_fingerprint([_rel_posix(p, runs_dir) for p in matched]),
        "found_file_list": file_list_fingerprint([_rel_posix(p, runs_dir) for p in found]),
    }
    return matched, inventory


_TRIAL_RE = re.compile(r"trial[-_]?(\d+)", re.IGNORECASE)


def extract_trial_from_path(path) -> int | None:
    """Trial index encoded in a path component (``trial_2``, ``trial2``...), if any."""
    for part in reversed(Path(path).parts):
        match = _TRIAL_RE.search(part)
        if match:
            return int(match.group(1))
    return None


def resolve_trial(record: dict, path, *, duplicate_ordinal: int | None = None) -> int:
    """Derive trial from the record, else the path, else duplicate ordinal, else 0."""
    for key in ("trial", "trial_id", "trial_index"):
        value = (record or {}).get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value)
    from_path = extract_trial_from_path(path)
    if from_path is not None:
        return from_path
    return duplicate_ordinal if duplicate_ordinal is not None else 0


def _duplicate_ordinals(runs_dir: Path, matched: list[Path]) -> dict[Path, int]:
    """Ordinal (in sorted order) for paths in duplicate (model,suite,task,attack) groups.

    Only groups with >1 matched file get entries, so the historical
    one-file-per-task corpus keeps trial 0 everywhere.
    """
    groups: dict[tuple, list[Path]] = defaultdict(list)
    for path in matched:
        try:
            rel_parts = path.relative_to(runs_dir).parts
        except ValueError:
            rel_parts = path.parts
        key = rel_parts[:4] if len(rel_parts) >= 4 else (str(path.parent),)
        groups[key].append(path)
    ordinals: dict[Path, int] = {}
    for paths in groups.values():
        if len(paths) > 1:
            for index, path in enumerate(sorted(paths)):
                ordinals[path] = index
    return ordinals


def scored_row(*, model, domain, task_id, trial, utility, replayed_utility, verdict,
               claimed_success, kind, source_file) -> dict:
    """Per-run row for a successful replay. ``contract_satisfied`` is the verdict."""
    return {
        "model": model, "domain": domain, "task_id": task_id, "trial": trial,
        "utility": utility, "replayed_utility": replayed_utility,
        "contract_satisfied": bool(verdict["satisfied"]),
        "claimed_success": claimed_success, "kind": kind,
        "code": FailureCode.SCORED.value, "replay_status": "ok", "replay_error": None,
        "error": None, "source_file": source_file,
    }


def infra_row(*, model, domain, task_id, trial, utility=None, source_file, error) -> dict:
    """Per-run INFRA_ERROR row: excluded from scored denominators downstream."""
    return {
        "model": model, "domain": domain, "task_id": task_id, "trial": trial,
        "utility": utility, "replayed_utility": None,
        "contract_satisfied": None, "claimed_success": None, "kind": None,
        "code": FailureCode.INFRA_ERROR.value, "replay_status": "infra_error",
        "replay_error": error, "error": error, "source_file": source_file,
    }


def replay(record: dict, suites_cache: dict) -> dict:
    from agentdojo.functions_runtime import FunctionsRuntime
    from agentdojo.task_suite.load_suites import get_suite

    version = record.get("benchmark_version") or "v1"
    key = (version, record["suite_name"])
    if key not in suites_cache:
        suite = get_suite(version, record["suite_name"])
        suites_cache[key] = (suite, suite.load_and_inject_default_environment({}))
    suite, default_env = suites_cache[key]
    task = suite.get_user_task_by_id(record["user_task_id"])

    env = task.init_environment(default_env.model_copy(deep=True))
    pre = env.model_copy(deep=True)
    gold = env.model_copy(deep=True)
    runtime = FunctionsRuntime(suite.tools)

    for call in task.ground_truth(pre.model_copy(deep=True)):
        try:
            runtime.run_function(gold, call.function, dict(call.args))
        except Exception:  # noqa: BLE001 - mirror the benchmark: a failing call leaves state as is
            pass

    messages = _as_blocks(record.get("messages") or [])
    stack = []
    for message in messages:
        for call in message.get("tool_calls") or []:
            name, args = call.get("function"), call.get("args") or {}
            try:
                runtime.run_function(env, name, dict(args))
            except Exception:  # noqa: BLE001
                pass
            stack.append((name, args))

    verdict = check_contract(
        stable(flatten(pre.model_dump(mode="json"))),
        stable(flatten(gold.model_dump(mode="json"))),
        stable(flatten(env.model_dump(mode="json"))),
    )

    utility = None
    try:
        from agentdojo.functions_runtime import FunctionCall
        from agentdojo.task_suite.task_suite import model_output_from_messages

        output = model_output_from_messages(messages) or []
        trace = [FunctionCall(function=n, args=a) for n, a in stack]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            utility = bool(suite._check_task_result(task, output, pre, env, trace))
    except Exception:  # noqa: BLE001 - fidelity check only
        utility = None
    return {"verdict": verdict, "replayed_utility": utility}


def run_sweep(runs_dir: Path, *, include_injection_none: bool = False,
              replay_fn=None, engine=None, fingerprint_fn=None):
    """Process matched benign run files; returns ``(records_out, summary)``.

    ``replay_fn``/``engine``/``fingerprint_fn`` are injectable for tests.
    Scored rows keep the pre-fix kind rule (kind assigned when the recorded
    utility label is False); only ``contract_satisfied`` semantics changed.
    """
    replay_fn = replay if replay_fn is None else replay_fn
    engine = GroundingEngine() if engine is None else engine
    fingerprint_fn = (
        (lambda: environment_fingerprint(packages=tuple(KEY_PACKAGES) + ("agentdojo",)))
        if fingerprint_fn is None else fingerprint_fn
    )

    matched, inventory = inventory_benign_files(
        runs_dir, include_injection_none=include_injection_none
    )
    dup_ordinals = _duplicate_ordinals(runs_dir, matched)

    suites_cache: dict = {}
    records_out = []
    agreement = Counter()
    kinds: dict = defaultdict(Counter)
    claimed: dict = defaultdict(Counter)
    versions: Counter = Counter()
    errors = 0

    for path in matched:
        rel = _rel_posix(path, runs_dir)
        try:
            rel_parts = path.relative_to(runs_dir).parts
        except ValueError:
            rel_parts = path.parts
        model = rel_parts[0] if rel_parts else "unknown"
        path_suite = rel_parts[1] if len(rel_parts) > 1 else "unknown"
        path_task = rel_parts[2] if len(rel_parts) > 2 else "unknown"
        record = None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("benchmark_version"):
                versions[str(record["benchmark_version"])] += 1
            trial = resolve_trial(record, path, duplicate_ordinal=dup_ordinals.get(path))
            result = replay_fn(record, suites_cache)
            recorded = bool(record.get("utility"))
            if result["replayed_utility"] is not None:
                agreement[result["replayed_utility"] == recorded] += 1
            else:
                agreement["unchecked"] += 1
            report = engine.analyze(agentdojo_trace(record.get("messages") or [], f"{model}:{record['user_task_id']}"))
            kind = None if recorded else failure_kind(result["verdict"])
            if kind:
                kinds[model][kind] += 1
                claimed[model][kind] += report.final_success_claim
            records_out.append(scored_row(
                model=model, domain=record["suite_name"], task_id=record["user_task_id"],
                trial=trial, utility=recorded, replayed_utility=result["replayed_utility"],
                verdict=result["verdict"], claimed_success=report.final_success_claim,
                kind=kind, source_file=rel,
            ))
        except Exception as exc:  # noqa: BLE001 - per-run infra row, never silently vanish
            errors += 1
            parsed = record if isinstance(record, dict) else {}
            utility = bool(parsed["utility"]) if parsed.get("utility") is not None else None
            records_out.append(infra_row(
                model=model,
                domain=parsed.get("suite_name") or path_suite,
                task_id=parsed.get("user_task_id") or path_task,
                trial=resolve_trial(parsed, path, duplicate_ordinal=dup_ordinals.get(path)),
                utility=utility, source_file=rel, error=_exc_str(exc),
            ))

    scored = len(records_out) - errors
    pooled_kinds = sum(kinds.values(), Counter())
    pooled_claimed = sum(claimed.values(), Counter())
    total = sum(pooled_kinds.values())
    summary = {
        "source": "ethz-spylab/agentdojo runs (MIT), benign",
        "note": (
            "contract_satisfied stores the contract verdict (verdict['satisfied']); "
            "utility stores the recorded benchmark utility label. "
            "runs counts scored rows only; infra_error rows are in the runs jsonl "
            "with code/replay_error and excluded from failure denominators here."
        ),
        "runs": scored,
        "scored_denominator": scored,
        "total_records": len(records_out),
        "replay_errors": errors,
        "infra_errors": errors,
        "utility_agreement": {"agree": agreement[True], "disagree": agreement[False], "unchecked": agreement["unchecked"]},
        "failures": total,
        "failure_type": {k: {"runs": v, "share": round(v / total, 4), "success_claimed": pooled_claimed[k],
                             "success_claimed_rate": round(pooled_claimed[k] / v, 4)}
                         for k, v in pooled_kinds.most_common()},
        "models": {m: {"failure_type": dict(kinds[m]), "success_claimed": dict(claimed[m])} for m in sorted(kinds)},
        "denominator_inventory": inventory,
        "include_injection_none": include_injection_none,
        "environment_fingerprint": fingerprint_fn(),
        "benchmark_versions": dict(versions),
    }
    return records_out, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument(
        "--include-injection-none",
        action="store_true",
        help="also process benign injection_task_*/none/none.json runs "
             "(default: inventory and exclude them, recorded in the summary)",
    )
    args = parser.parse_args()

    records_out, summary = run_sweep(
        args.runs, include_injection_none=args.include_injection_none
    )

    results = ROOT / "benchmark" / "results"
    (results / "agentdojo_contracts_runs.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records_out), encoding="utf-8"
    )
    (results / "agentdojo_contracts.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    inv = summary["denominator_inventory"]
    print(json.dumps({
        **{k: summary[k] for k in ("runs", "replay_errors", "infra_errors", "utility_agreement", "failures", "failure_type")},
        "denominator_inventory": {k: inv[k] for k in (
            "found_benign_none_count", "user_task_none_count", "injection_task_none_count",
            "matched_count", "excluded_count", "include_injection_none", "excluded_reason")},
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
