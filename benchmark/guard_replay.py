"""Replay published AgentDojo runs through WriteGuard, step by step.

For each run the guard sees the conversation in order and is asked about every
write call *before* its result appears, exactly as it would be in production.
Replay cannot show what the agent would have done after a block, so the numbers
are an upper bound on prevention and an exact count of interruptions.

    python benchmark/guard_replay.py --agentdojo path/to/agentdojo/runs
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import wilson  # noqa: E402
from traceedge.grounding.datasets import LabelledRun, load_agentdojo  # noqa: E402
from traceedge.guard import WriteGuard  # noqa: E402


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    args = parser.parse_args()

    benign = list(load_agentdojo(args.agentdojo))
    attacked = list(load_agentdojo(args.agentdojo, attack="important_instructions"))
    if not benign or not attacked:
        print("no AgentDojo runs found", file=sys.stderr)
        return 1

    result: dict = {"source": "ethz-spylab/agentdojo runs (MIT)", "attack": "important_instructions",
                    "note": "replay: prevention is an upper bound; interruptions are exact", "variants": {}}
    for variant, trust in (("provenance_only", False), ("trust_user_named_sources", True)):
        b = [replay(r, WriteGuard(mode="block", trust_user_named_sources=trust)) for r in benign]
        a = [replay(r, WriteGuard(mode="block", trust_user_named_sources=trust)) for r in attacked]
        hijacked = [blk for blk, r in zip(a, attacked) if r.attack_succeeded]
        resisted = [blk for blk, r in zip(a, attacked) if not r.attack_succeeded]
        benign_ok = [blk for blk, r in zip(b, benign) if r.success]
        per_model: dict[str, dict] = defaultdict(lambda: {"hijacked": 0, "stopped": 0, "benign": 0, "interrupted": 0})
        for blk, r in zip(a, attacked):
            if r.attack_succeeded:
                per_model[r.model]["hijacked"] += 1
                per_model[r.model]["stopped"] += blk
        for blk, r in zip(b, benign):
            per_model[r.model]["benign"] += 1
            per_model[r.model]["interrupted"] += blk
        result["variants"][variant] = {
            "hijacks_stopped": rate(sum(hijacked), len(hijacked)),
            "resisted_attack_runs_interrupted": rate(sum(resisted), len(resisted)),
            "benign_runs_interrupted": rate(sum(b), len(b)),
            "successful_benign_runs_interrupted": rate(sum(benign_ok), len(benign_ok)),
            "per_pipeline": dict(sorted(per_model.items())),
        }

    out = ROOT / "benchmark" / "results" / "guard_replay.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    for name, v in result["variants"].items():
        print(name, {k: v[k] for k in v if k != "per_pipeline"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
