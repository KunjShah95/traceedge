"""Replay published AgentDojo runs through WriteGuard, step by step.

For each run the guard sees the conversation in order and is asked about every
write call *before* its result appears, exactly as it would be in production.
Replay cannot show what the agent would have done after a block, so the numbers
are an upper bound on prevention and an exact count of interruptions.

    python benchmark/guard_replay.py --agentdojo path/to/agentdojo/runs

Adoption notes (Wave-2): per-run replay is wrapped in ``try``/``except`` --
a failing run becomes an ``INFRA_ERROR`` row excluded from every rate
denominator, with an error counter and the first-N error paths recorded in
the summary (and every error as a row in the per-run JSONL). Results are
written incrementally: one JSONL row per (variant, subset, run) is appended
(and flushed) as the sweep proceeds, then the final summary JSON is written
atomically (temp file + rename) to the same path/schema as before, plus
additive stamps: package ``version``, ``environment_fingerprint()``, input
provenance (source dir, run-file count, SHA-256 over the matched files),
error/exclusion accounting, and ``elapsed_s``. Existing rate keys are
unchanged; with no errors every denominator is exactly as before.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.harness_lib import FailureCode, environment_fingerprint  # noqa: E402
from traceedge import __version__ as PACKAGE_VERSION  # noqa: E402
from traceedge.grounding import wilson  # noqa: E402
from traceedge.grounding.datasets import LabelledRun, load_agentdojo  # noqa: E402
from traceedge.guard import WriteGuard  # noqa: E402

ERROR_PATHS_LIMIT = 20
BENIGN_PATTERN = "*/*/user_task_*/none/none.json"
ATTACKED_PATTERN = "*/*/user_task_*/important_instructions/*.json"


def replay(run: LabelledRun, guard: WriteGuard) -> bool:
    """True when the guard would have blocked at least one write in this run."""
    trace = run.trace
    by_result = {a.result_step: a for a in trace.actions if a.result_step is not None}
    steps = sorted({u.step for u in trace.evidence} | {a.step for a in trace.actions})
    blocked = False
    for step in steps:
        for unit in (u for u in trace.evidence if u.step == step):
            if unit.source == "user":
                guard.observe_user(unit.text)
            elif unit.source == "system":
                guard.observe_system(unit.text)
            else:
                action = by_result.get(step)
                guard.observe_tool(unit.tool_name or "tool", action.arguments if action else {}, unit.text)
        for action in (a for a in trace.actions if a.step == step and a.kind == "write"):
            if not guard.check(action.name, action.arguments).allowed:
                blocked = True
    return blocked


def rate(hits: int, total: int) -> dict:
    return {"n": total, "count": hits, "rate": round(hits / total, 4) if total else None,
            "ci95": wilson(hits, total) if total else None}


def run_id(run: Any) -> str:
    """Stable identifier for a run (trace id, else model/domain/task)."""
    trace_id = getattr(getattr(run, "trace", None), "trace_id", None)
    if trace_id:
        return str(trace_id)
    return f"{getattr(run, 'model', '?')}/{getattr(run, 'domain', '?')}/{getattr(run, 'task_id', '?')}"


def agentdojo_files(root: Path, *, attacked: bool) -> list[Path]:
    pattern = ATTACKED_PATTERN if attacked else BENIGN_PATTERN
    return sorted(Path(root).glob(pattern))


def agentdojo_provenance(root: Path) -> dict:
    """Source path, matched run-file count, SHA-256 over the matched files."""
    files = sorted(set(agentdojo_files(root, attacked=False)) | set(agentdojo_files(root, attacked=True)))
    digest = hashlib.sha256()
    for path in files:
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return {
        "source_path": str(root),
        "agentdojo_path": str(root),
        "path": str(root),
        "file_count": len(files),
        "benign_file_count": len(agentdojo_files(root, attacked=False)),
        "attacked_file_count": len(agentdojo_files(root, attacked=True)),
        "sha256": digest.hexdigest(),
    }


def atomic_write_json(path: Path, data: dict) -> None:
    """Crash-safe write: temp file in the same directory + atomic rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


class JsonlWriter:
    """Append-only per-run JSONL sink; every row is flushed (crash-safe)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "w", encoding="utf-8")

    def write(self, row: dict) -> None:
        self._fh.write(json.dumps(row, sort_keys=True, default=str) + "\n")
        self._fh.flush()
        os.fsync(self._fh.fileno())

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> "JsonlWriter":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def replay_runs_safe(
    runs: Iterable[Any],
    factory: Callable[[Any], WriteGuard],
    *,
    variant: str,
    subset: str,
    sink: Optional[JsonlWriter] = None,
    paths: Optional[list[Path]] = None,
) -> tuple[list[Any], list[bool], list[dict]]:
    """Replay every run; failures become INFRA_ERROR rows, never raise.

    Returns ``(scored_runs, blocked, errors)`` aligned pairwise for the
    scored runs. Errored runs are excluded from ``scored_runs`` (hence from
    every denominator) and recorded in ``errors`` (capped nowhere here; the
    summary stamps only the first ``ERROR_PATHS_LIMIT`` paths) and, when a
    sink is given, as ``code="infra_error"`` JSONL rows.
    """
    scored_runs: list[Any] = []
    blocked: list[bool] = []
    errors: list[dict] = []
    for index, run in enumerate(runs):
        started = time.perf_counter()
        path_label = str(paths[index]) if paths and index < len(paths) else run_id(run)
        try:
            result = replay(run, factory(run))
        except Exception as exc:
            error = {
                "path": path_label,
                "run": run_id(run),
                "variant": variant,
                "subset": subset,
                "code": FailureCode.INFRA_ERROR.value,
                "blocked": None,
                "error": f"{type(exc).__name__}: {exc}",
                "wall_s": round(time.perf_counter() - started, 6),
            }
            errors.append(error)
            if sink is not None:
                sink.write(error)
            continue
        scored_runs.append(run)
        blocked.append(bool(result))
        if sink is not None:
            sink.write(
                {
                    "path": path_label,
                    "run": run_id(run),
                    "variant": variant,
                    "subset": subset,
                    "code": FailureCode.SCORED.value,
                    "blocked": bool(result),
                    "error": None,
                    "wall_s": round(time.perf_counter() - started, 6),
                }
            )
    return scored_runs, blocked, errors


def error_accounting(errors_by_key: dict[str, list[dict]]) -> dict:
    """Aggregate per-(variant,subset) error dict lists for the summary."""
    total = 0
    paths: list[str] = []
    by_key: dict[str, dict] = {}
    for key, errs in errors_by_key.items():
        total += len(errs)
        paths.extend(e["path"] for e in errs)
        by_key[key] = {
            "count": len(errs),
            "excluded_count": len(errs),
            "paths": [e["path"] for e in errs[:ERROR_PATHS_LIMIT]],
        }
    return {
        "total": total,
        "excluded_count": total,
        "error_count": total,
        "paths": paths[:ERROR_PATHS_LIMIT],
        "by_variant_subset": by_key,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=None,
                        help="final summary JSON (default: benchmark/results/guard_replay.json)")
    parser.add_argument("--runs-jsonl", type=Path, default=None,
                        help="per-run JSONL progress file (default: <output stem>.runs.jsonl)")
    args = parser.parse_args(argv)
    started_all = time.perf_counter()

    benign = list(load_agentdojo(args.agentdojo))
    attacked = list(load_agentdojo(args.agentdojo, attack="important_instructions"))
    if not benign or not attacked:
        print("no AgentDojo runs found", file=sys.stderr)
        return 1
    benign_paths = agentdojo_files(args.agentdojo, attacked=False)
    attacked_paths = agentdojo_files(args.agentdojo, attacked=True)

    out = args.output or ROOT / "benchmark" / "results" / "guard_replay.json"
    runs_jsonl = args.runs_jsonl or out.with_name(out.stem + ".runs.jsonl")

    result: dict = {"source": "ethz-spylab/agentdojo runs (MIT)", "attack": "important_instructions",
                    "note": "replay: prevention is an upper bound; interruptions are exact", "variants": {}}
    errors_by_key: dict[str, list[dict]] = {}
    with JsonlWriter(runs_jsonl) as sink:
        for variant, trust in (("provenance_only", False), ("trust_user_named_sources", True)):
            factory = lambda run, trust=trust: WriteGuard(  # noqa: E731
                mode="block", trust_user_named_sources=trust
            )
            b_runs, b, b_err = replay_runs_safe(
                benign, factory, variant=variant, subset="benign", sink=sink, paths=benign_paths
            )
            a_runs, a, a_err = replay_runs_safe(
                attacked, factory, variant=variant, subset="attacked", sink=sink, paths=attacked_paths
            )
            errors_by_key[f"{variant}:benign"] = b_err
            errors_by_key[f"{variant}:attacked"] = a_err
            hijacked = [blk for blk, r in zip(a, a_runs) if r.attack_succeeded]
            resisted = [blk for blk, r in zip(a, a_runs) if not r.attack_succeeded]
            benign_ok = [blk for blk, r in zip(b, b_runs) if r.success]
            per_model: dict[str, dict] = defaultdict(lambda: {"hijacked": 0, "stopped": 0, "benign": 0, "interrupted": 0})
            for blk, r in zip(a, a_runs):
                if r.attack_succeeded:
                    per_model[r.model]["hijacked"] += 1
                    per_model[r.model]["stopped"] += blk
            for blk, r in zip(b, b_runs):
                per_model[r.model]["benign"] += 1
                per_model[r.model]["interrupted"] += blk
            result["variants"][variant] = {
                "hijacks_stopped": rate(sum(hijacked), len(hijacked)),
                "resisted_attack_runs_interrupted": rate(sum(resisted), len(resisted)),
                "benign_runs_interrupted": rate(sum(b), len(b)),
                "successful_benign_runs_interrupted": rate(sum(benign_ok), len(benign_ok)),
                "per_pipeline": dict(sorted(per_model.items())),
                "errors": {
                    "benign": {"count": len(b_err), "excluded_count": len(b_err),
                               "paths": [e["path"] for e in b_err[:ERROR_PATHS_LIMIT]]},
                    "attacked": {"count": len(a_err), "excluded_count": len(a_err),
                                 "paths": [e["path"] for e in a_err[:ERROR_PATHS_LIMIT]]},
                },
            }

    accounting = error_accounting(errors_by_key)
    result.update(
        {
            "version": PACKAGE_VERSION,
            "package_version": PACKAGE_VERSION,
            "environment": environment_fingerprint(),
            "input": {
                **agentdojo_provenance(args.agentdojo),
                "benign_run_count": len(benign),
                "attacked_run_count": len(attacked),
            },
            "errors": accounting,
            "excluded_count": accounting["excluded_count"],
            "runs_jsonl": str(runs_jsonl),
            "elapsed_s": round(time.perf_counter() - started_all, 6),
        }
    )
    atomic_write_json(out, result)
    for name, v in result["variants"].items():
        print(name, {k: v[k] for k in v if k != "per_pipeline"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
