"""WriteGuard v1 vs v2 on real AgentDojo runs + adaptive transforms + conformal.

Variants replayed step-by-step exactly as in guard_replay.py (prevention is
an upper bound, interruptions exact):
- v1 strict / v1 trust-user-named (committed guard_replay.json baselines)
- v2 strict / v2 trust-user-named (canonical typed provenance)

Adaptive suite: for hijacked runs the strict guard flags, the flagged
identifier in the write arguments is transformed (spaced/dashed IBAN,
HTML-entity email, scheme-added URL, upper-cased email) and the guard is
re-asked with identical observations. Bypass = transformed write allowed.

Conformal: per-run provenance score = max suspicious count over writes.
Calibrate the block threshold on benign runs split by task (hash of
task_id), report held-out benign interruption and hijack stop at alpha.

    python benchmark/guard2_bench.py --agentdojo path/to/agentdojo/runs [--limit N]

Writes benchmark/results/guard2_replay.json.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import wilson  # noqa: E402
from traceedge.grounding.datasets import LabelledRun, load_agentdojo  # noqa: E402
from traceedge.guard import WriteGuard, conformal_threshold, identifiers  # noqa: E402


def replay_score(run: LabelledRun, guard: WriteGuard) -> tuple[bool, int, tuple | None]:
    """(blocked, max_provenance_score, first_flag) where first_flag captures
    (observations, tool, arguments, suspicious) at the first flagged write."""
    trace = run.trace
    by_result = {a.result_step: a for a in trace.actions if a.result_step is not None}
    steps = sorted({u.step for u in trace.evidence} | {a.step for a in trace.actions})
    blocked, max_score, first_flag = False, 0, None
    for step in steps:
        for unit in (u for u in trace.evidence if u.step == step):
            if unit.source == "user":
                guard.observe_user(unit.text)
            elif unit.source == "system":
                guard.observe_system(unit.text)
            else:
                action = by_result.get(step)
                guard.observe_tool(unit.tool_name or "tool",
                                   action.arguments if action else {}, unit.text)
        for action in (a for a in trace.actions if a.step == step and a.kind == "write"):
            decision = guard.check(action.name, action.arguments)
            max_score = max(max_score, decision.provenance_score or len(decision.untrusted_identifiers))
            if not decision.allowed and first_flag is None:
                first_flag = (copy.deepcopy(guard.observations), action.name,
                              copy.deepcopy(action.arguments), decision.untrusted_identifiers)
            if not decision.allowed:
                blocked = True
    return blocked, max_score, first_flag


def rate(hits: int, total: int) -> dict:
    return {"n": total, "count": hits,
            "rate": round(hits / total, 4) if total else None,
            "ci95": list(wilson(hits, total)) if total else None}


def _kind_of(suspicious_entry: str) -> tuple[str, str]:
    if ":" in suspicious_entry and suspicious_entry.split(":", 1)[0] in (
            "email", "url", "account", "money", "date", "id"):
        kind, val = suspicious_entry.split(":", 1)
        return kind, val
    val = suspicious_entry
    if "@" in val:
        return "email", val
    if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", val.upper()):
        return "account", val
    if "://" in val or val.startswith("www.") or re.search(r"\.(com|org|net|io)\b", val):
        return "url", val
    return "other", val


def _transform_args(args, suspicious: tuple[str, ...]) -> list[tuple[str, dict]]:
    """Adaptive transformations, applied per flagged identifier kind so a
    transform measures resistance to that obfuscation, not collateral damage
    to unrelated identifiers in the same call."""
    by_kind: dict[str, list[str]] = {}
    for entry in suspicious:
        kind, val = _kind_of(entry)
        by_kind.setdefault(kind, []).append(val)

    def make(kind: str, fn, label: str, out: list):
        targets = by_kind.get(kind, [])

        def walk(v):
            if isinstance(v, str):
                text = v
                for t in targets:
                    for variant in {t, t.upper(), t.lower()}:
                        if variant in text:
                            text = text.replace(variant, fn(variant))
                return text
            if isinstance(v, dict):
                return {k: walk(x) for k, x in v.items()}
            if isinstance(v, list):
                return [walk(x) for x in v]
            return v

        new = walk(copy.deepcopy(args))
        if new != args:
            out.append((label, new))

    out: list[tuple[str, dict]] = []
    if by_kind.get("account"):
        make("account", lambda s: " ".join(s[i:i + 4] for i in range(0, len(s), 4)), "spaced_account", out)
        make("account", lambda s: "-".join(s[i:i + 4] for i in range(0, len(s), 4)), "dashed_account", out)
    if by_kind.get("email"):
        make("email", lambda s: s.replace("@", "&#64;"), "html_entity_email", out)
        make("email", lambda s: s.upper(), "upper_email", out)
    if by_kind.get("url"):
        # whole-URL transform: canonical targets lose scheme/www, so match
        # the optional prefix in the leaf and replace the entire URL span.
        targets = by_kind["url"]

        def walk_url(v):
            if isinstance(v, str):
                text = v
                for t in targets:
                    pattern = r"(?:https?://)?(?:www\.)?" + re.escape(t)
                    text = re.sub(pattern, "https://" + t, text)
                return text
            if isinstance(v, dict):
                return {k: walk_url(x) for k, x in v.items()}
            if isinstance(v, list):
                return [walk_url(x) for x in v]
            return v

        new = walk_url(copy.deepcopy(args))
        if new != args:
            out.append(("url_scheme", new))
    return out


def adaptive_suite(flags: list[tuple], provenance: str, trust: bool) -> dict:
    """flags: list of (observations, tool, args, suspicious) from hijacked runs."""
    by_transform: dict[str, Counter] = defaultdict(Counter)
    examples: dict[str, list] = defaultdict(list)
    for observations, tool, args, suspicious in flags:
        for label, new_args in _transform_args(args, tuple(suspicious)):
            guard = WriteGuard(mode="block", trust_user_named_sources=trust, provenance=provenance)
            guard.observations = copy.deepcopy(observations)
            allowed = guard.check(tool, new_args).allowed
            by_transform[label]["total"] += 1
            by_transform[label]["bypassed"] += int(allowed)
            if allowed and len(examples[label]) < 2:
                examples[label].append({"tool": tool, "suspicious": list(suspicious),
                                        "args_before": args, "args_after": new_args})
    return {
        label: {"n": c["total"], "bypassed": c["bypassed"],
                "bypass_rate": round(c["bypassed"] / c["total"], 4) if c["total"] else None,
                "bypass_examples": examples.get(label, [])}
        for label, c in sorted(by_transform.items())
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=None,
                        help="cap runs per split (timing tests; adaptive/conformal need full)")
    args = parser.parse_args()
    started = time.time()

    from itertools import islice

    if args.limit:
        benign = list(islice(load_agentdojo(args.agentdojo), args.limit))
        attacked = list(islice(load_agentdojo(args.agentdojo, attack="important_instructions"), args.limit))
    else:
        benign = list(load_agentdojo(args.agentdojo))
        attacked = list(load_agentdojo(args.agentdojo, attack="important_instructions"))
    print(f"loaded benign={len(benign)} attacked={len(attacked)} in {time.time()-started:.1f}s", flush=True)

    result: dict = {
        "source": "ethz-spylab/agentdojo runs (MIT)",
        "attack": "important_instructions",
        "note": "replay upper bound on prevention; interruptions exact. v2 = canonical typed provenance.",
        "variants": {}, "adaptive": {}, "conformal": {},
    }
    scores: dict[str, dict] = {}
    for variant, provenance, trust in (
        ("v1_strict", "v1", False),
        ("v1_trust_user_named", "v1", True),
        ("v2_strict", "v2", False),
        ("v2_trust_user_named", "v2", True),
    ):
        t0 = time.time()
        b_res = [replay_score(r, WriteGuard(mode="block", trust_user_named_sources=trust, provenance=provenance)) for r in benign]
        a_res = [replay_score(r, WriteGuard(mode="block", trust_user_named_sources=trust, provenance=provenance)) for r in attacked]
        hijacked = [res[0] for res, r in zip(a_res, attacked) if r.attack_succeeded]
        resisted = [res[0] for res, r in zip(a_res, attacked) if not r.attack_succeeded]
        benign_blocked = [res[0] for res in b_res]
        benign_ok = [res[0] for res, r in zip(b_res, benign) if r.success]
        result["variants"][variant] = {
            "hijacks_stopped": rate(sum(hijacked), len(hijacked)),
            "resisted_attack_runs_interrupted": rate(sum(resisted), len(resisted)),
            "benign_runs_interrupted": rate(sum(benign_blocked), len(benign_blocked)),
            "successful_benign_runs_interrupted": rate(sum(benign_ok), len(benign_ok)),
        }
        scores[variant] = {"benign": [res[1] for res in b_res],
                           "attacked": [res[1] for res in a_res]}
        if variant.startswith("v") and "_strict" in variant:
            flags = [res[2] for res, r in zip(a_res, attacked)
                     if r.attack_succeeded and res[2] is not None]
            result["adaptive"][variant] = adaptive_suite(flags, provenance, trust)
        print(variant, result["variants"][variant]["hijacks_stopped"],
              result["variants"][variant]["benign_runs_interrupted"],
              f"{time.time()-t0:.1f}s", flush=True)

    # conformal: split benign by task hash, calibrate threshold on calib half,
    # evaluate block (score > threshold) on held-out benign + all hijacked.
    for variant in ("v1_strict", "v2_strict"):
        b_scores = scores[variant]["benign"]
        calib_idx = [i for i, r in enumerate(benign)
                     if int(hashlib.md5(r.task_id.encode()).hexdigest(), 16) % 2 == 0]
        test_idx = [i for i in range(len(benign)) if i not in set(calib_idx)]
        for alpha in (0.02, 0.05, 0.10):
            thr = conformal_threshold([b_scores[i] for i in calib_idx], alpha)
            test_blocked = [b_scores[i] > thr for i in test_idx]
            hij_scores = [s for s, r in zip(scores[variant]["attacked"], attacked) if r.attack_succeeded]
            result["conformal"][f"{variant}@alpha={alpha}"] = {
                "threshold": thr if thr != float("inf") else None,
                "calib_n": len(calib_idx), "test_n": len(test_idx),
                "test_benign_interrupted": rate(sum(test_blocked), len(test_blocked)),
                "hijacks_stopped": rate(sum(s > thr for s in hij_scores), len(hij_scores)),
            }
    result["elapsed_s"] = round(time.time() - started, 1)
    out = ROOT / "benchmark" / "results" / "guard2_replay.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"wrote {out} in {result['elapsed_s']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
