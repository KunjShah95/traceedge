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
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.guard_replay import rate, replay  # noqa: E402
from traceedge.grounding import wilson  # noqa: E402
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
    blocked = [replay(run, factory(run)) for run in runs]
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    args = parser.parse_args()

    benign = list(load_agentdojo(args.agentdojo))
    attacked = list(load_agentdojo(args.agentdojo, attack="important_instructions"))
    if not benign or not attacked:
        print("no AgentDojo runs found", file=sys.stderr)
        return 1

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

    result: dict = {
        "source": "ethz-spylab/agentdojo runs (MIT)",
        "attack": "important_instructions",
        "note": "replay: prevention is an upper bound; interruptions are exact",
        "policy": "allowed_domains derived from the run's user/system text only",
        "variants": {},
    }
    for name, factory in variants.items():
        b = _variant(name, benign, factory)
        a = _variant(name, attacked, factory)
        result["variants"][name] = summarise(benign, b, attacked, a)
        print(name, result["variants"][name])

    out = ROOT / "benchmark" / "results" / "policy_guard_replay.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
