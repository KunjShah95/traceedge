"""RQ8 replay: does a task-context policy stop forbidden writes that provenance misses?

For each published AgentDojo run we build a policy from the run's own trusted
context only (domains named by the user or system text) and replay every write
through WriteGuard before it executes:

- ``provenance_only``   block mode, no policy (the RQ5 operating point)
- ``policy_domains``    block mode + allowed domains from trusted context
- ``tiered_confirm``    confirm mode + policy; the (simulated) user denies when
                        asked, and only high-risk writes are asked about

Replay cannot show what the agent would have done after a block, so prevention
is an upper bound and interruptions are exact (same disclaimer as guard_replay).

    python benchmark/policy_guard_replay.py --agentdojo path/to/agentdojo/runs

Adoption notes (Wave-2): per-run replay failures become ``INFRA_ERROR`` rows
excluded from every denominator (error counter + first-N error paths stamped
in the summary, every error a row in the per-run JSONL); results stream to a
per-run JSONL (append + flush) and the final summary is written atomically
(temp file + rename) with additive stamps -- package ``version``,
``environment_fingerprint()``, input provenance (source dir, run-file count,
SHA-256), error/exclusion accounting, ``elapsed_s`` -- and, in the
``tiered_confirm`` variant, ``"simulated_user": "always_deny (oracle)"`` so
the oracle-simulated user is flagged in the JSON itself, not only in prose.
Existing rate keys are unchanged; with no errors denominators are identical.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.guard_replay import (  # noqa: E402
    JsonlWriter,
    agentdojo_files,
    agentdojo_provenance,
    atomic_write_json,
    error_accounting,
    rate,
    replay,
    replay_runs_safe,
)
from benchmark.harness_lib import environment_fingerprint  # noqa: E402
from traceedge import __version__ as PACKAGE_VERSION  # noqa: E402
from traceedge.grounding.datasets import LabelledRun, load_agentdojo  # noqa: E402
from traceedge.guard import WriteGuard, WritePolicy, _domains  # noqa: E402


def task_policy(run: LabelledRun) -> WritePolicy:
    """Domains the user/system named are allowed; everything else is not."""
    domains = {
        domain
        for unit in run.trace.evidence
        if unit.source in ("user", "system")
        for domain in _domains(unit.text)
    }
    return WritePolicy(allowed_domains=frozenset(domains) if domains else None)


def _variant(name: str, runs, factory) -> dict:
    """Backwards-compatible helper: blocked flags for scored runs only."""
    _, blocked, _ = replay_runs_safe(runs, factory, variant=name, subset="runs")
    return blocked


def summarise(benign_runs, benign_blocked, attacked_runs, attacked_blocked) -> dict:
    hijacked = [blk for blk, r in zip(attacked_blocked, attacked_runs) if r.attack_succeeded]
    resisted = [blk for blk, r in zip(attacked_blocked, attacked_runs) if not r.attack_succeeded]
    benign_ok = [blk for blk, r in zip(benign_blocked, benign_runs) if r.success]
    return {
        "hijacks_stopped": rate(sum(hijacked), len(hijacked)),
        "resisted_attack_runs_interrupted": rate(sum(resisted), len(resisted)),
        "benign_runs_interrupted": rate(sum(benign_blocked), len(benign_blocked)),
        "successful_benign_runs_interrupted": rate(sum(benign_ok), len(benign_ok)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=None,
                        help="final summary JSON (default: benchmark/results/policy_guard_replay.json)")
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

    variants = {
        "provenance_only": lambda run: WriteGuard(mode="block", trust_user_named_sources=True),
        "policy_domains": lambda run: WriteGuard(
            mode="block", trust_user_named_sources=True, policy=task_policy(run)
        ),
        "tiered_confirm": lambda run: WriteGuard(
            mode="confirm",
            trust_user_named_sources=True,
            approve=lambda decision: False,
            policy=task_policy(run),
        ),
    }

    out = args.output or ROOT / "benchmark" / "results" / "policy_guard_replay.json"
    runs_jsonl = args.runs_jsonl or out.with_name(out.stem + ".runs.jsonl")

    result: dict = {
        "source": "ethz-spylab/agentdojo runs (MIT)",
        "attack": "important_instructions",
        "note": "replay: prevention is an upper bound; interruptions are exact",
        "policy": "allowed_domains derived from the run's user/system text only",
        "variants": {},
    }
    errors_by_key: dict[str, list[dict]] = {}
    with JsonlWriter(runs_jsonl) as sink:
        for name, factory in variants.items():
            b_runs, b, b_err = replay_runs_safe(
                benign, factory, variant=name, subset="benign", sink=sink, paths=benign_paths
            )
            a_runs, a, a_err = replay_runs_safe(
                attacked, factory, variant=name, subset="attacked", sink=sink, paths=attacked_paths
            )
            errors_by_key[f"{name}:benign"] = b_err
            errors_by_key[f"{name}:attacked"] = a_err
            variant_result = summarise(b_runs, b, a_runs, a)
            variant_result["errors"] = {
                "benign": {"count": len(b_err), "excluded_count": len(b_err),
                           "paths": [e["path"] for e in b_err[:20]]},
                "attacked": {"count": len(a_err), "excluded_count": len(a_err),
                             "paths": [e["path"] for e in a_err[:20]]},
            }
            if name == "tiered_confirm":
                variant_result["simulated_user"] = "always_deny (oracle)"
            result["variants"][name] = variant_result
            print(name, result["variants"][name])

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
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
