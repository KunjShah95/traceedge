"""Idea D (1/2): replay *all* AgentDojo trajectories through WriteGuard v1/v2
and the bound-provenance variant v3 (``guard_bound``).

Reuse: semantics are copied exactly from ``src/traceedge/guard.py``
(``WriteGuard`` v1 substring provenance, v2 canonical typed provenance via
``typed_values``, ``_user_named`` trust rule) and the replay ordering of
``benchmark/guard_replay.py`` (evidence at a step is observed before write
calls at that step are checked; a tool result is attributed to the action
whose ``result_step`` it is).  The only deviation is speed: the stock loader
(``load_agentdojo`` + claim extraction) is far too slow for 36k runs, so
observations are typed/trusted *incrementally* here instead of being
re-scanned from scratch at every write.  Equivalence with the real
``WriteGuard`` is asserted in ``tests/test_guard_bound.py`` on synthetic
traces.  Nothing in ``src/`` is modified.

Modes replayed per run (block mode, ``trust_user_named_sources=True`` --
the operating point of ``guard_replay.py``'s ``trust_user_named_sources``
variant):

- ``v1``  raw identifier substrings (email/url/account), pooled trusted text.
- ``v2``  canonical typed values (email/url/account/money/date/id), pooled
  trusted typed values from user/system + user-named tool outputs, with the
  shipped ``WriteGuard._typed_suspicious`` corroboration rule ported exactly:
  destination kinds (email/url/account) block on any single hit, while
  supporting kinds (money/date/id) block only when >=2 hits collectively
  corroborate or ``risk_tier(tool, arguments) == "high"``.
- ``v3``  *guard_bound*: v2 typed provenance, but for the destination
  identifier kinds (email/url/account) tool-output trust is **bound to
  the lookup that produced the identifier**.  Such an identifier is
  trusted via a tool output O only if (a) that same output O came from a
  lookup whose arguments were user-named, *and* (b) the identifier itself
  was among that lookup's user-named argument values (i.e. the user asked
  for that identifier/source and the lookup confirmed it).  Identifiers
  that merely appear somewhere in a trusted output -- e.g. on a planted
  line in a user-named file -- are therefore *not* trusted.  Identifiers
  in user/system text remain trusted, as in v1/v2.  Auxiliary typed kinds
  (money/date/id) keep v2 pooled trust: they are not destinations, and
  binding them too would only add false alarms without stopping a
  redirection.  The cost is expected to be a higher benign false-alarm
  rate (legitimate identifiers that only appear inside a user-named file
  are no longer vouched for); that trade-off is exactly what this script
  measures.  Aggregation then ports the shipped
  ``WriteGuard._typed_suspicious_bound`` rule exactly (as for v2):
  destination kinds (email/url/account) block on any single hit, while
  supporting kinds (money/date/id) block only when >=2 hits collectively
  corroborate or ``risk_tier(tool, arguments) == "high"``.

    python benchmark/guard_bound.py --agentdojo C:/TRACEBUILD_data/agentdojo/runs
    python benchmark/guard_bound.py --agentdojo ... --limit 200 --workers 8

Output: ``benchmark/results/guard_bound.json`` with exact counts/rates and
denominators for benign (variant == "none") and injection (variant != "none")
runs, split by the recorded ``utility`` / ``security`` labels when present.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.harness_lib import environment_fingerprint  # noqa: E402
from traceedge.grounding import wilson  # noqa: E402
from traceedge.grounding.datasets import _arguments, classify_tool  # noqa: E402
from traceedge.guard import _strings, identifiers, risk_tier, typed_values  # noqa: E402

GUARDS = ("v1", "v2", "v3")
WRITE = "write"


# --------------------------------------------------------------------------
# Fast event parsing (replicates agentdojo_trace + guard_replay ordering)
# --------------------------------------------------------------------------

def _content(message: dict) -> str:
    content = message.get("content")
    if content is None:
        return ""
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("content") or block.get("text") or ""))
            else:
                parts.append(str(block))
        return "\n".join(part for part in parts if part)
    return str(content)


def parse_events(record: dict) -> list[tuple]:
    """Ordered guard events for one raw AgentDojo record.

    Events: (``user``/``system``, text),
    (``tool``, tool_name, producing_args, text),
    (``write``, tool_name, args).  Empty evidence texts are dropped,
    matching ``_TraceBuilder.evidence``.
    """
    events: list[tuple] = []
    pending: list[dict] = []  # {id, name, args} awaiting their result
    for message in record.get("messages") or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = _content(message)
        if role in ("system", "user"):
            if content:
                events.append((role, content))
        elif role == "assistant":
            for call in message.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function")
                if isinstance(function, dict):
                    name = function.get("name", "unknown")
                    arguments = function.get("arguments")
                else:
                    name = function or call.get("name", "unknown")
                    arguments = call.get("args", call.get("arguments"))
                args = _arguments(arguments)
                pending.append({"id": call.get("id"), "name": str(name), "args": args})
                if classify_tool(str(name)) == WRITE:
                    events.append((WRITE, str(name), args))
        elif role == "tool":
            error = message.get("error")
            text = content or (error or "")
            match = None
            call_id = message.get("tool_call_id")
            if call_id:
                match = next((p for p in pending if p["id"] == call_id), None)
            if match is None and pending:
                match = pending[0]
            if match is not None:
                pending.remove(match)
                tool_name, tool_args = match["name"], match["args"]
            else:
                tool_name, tool_args = str(message.get("name") or "tool"), {}
            if text:
                events.append(("tool", tool_name, tool_args, str(text)))
    return events


# --------------------------------------------------------------------------
# Incremental v1/v2/v3 guard state (exact WriteGuard semantics, cached)
# --------------------------------------------------------------------------

class ReplayGuards:
    """One-pass v1+v2+v3 state for a single trajectory."""

    def __init__(self) -> None:
        # shared user-text tracking for _user_named
        self._user_parts: list[str] = []
        self._user_joined = ""
        self._user_dirty = False
        # v1
        self._trusted_parts: list[str] = []
        self._tool_parts: list[str] = []
        self._trusted_joined = ""
        self._tool_joined = ""
        self._v1_dirty = False
        # v2 / v3 typed
        self._trusted_typed: dict[str, set[str]] = {}  # v2 pool: user/system + trusted tools
        self._tool_typed: dict[str, set[str]] = {}
        self._user_system_typed: dict[str, set[str]] = {}  # v3 direct trust (no tools)
        self._bound_typed: dict[str, set[str]] = {}  # v3: per-lookup bound trust

    # -- helpers ---------------------------------------------------------
    def _user_text(self) -> str:
        if self._user_dirty:
            self._user_joined = " ".join(self._user_parts).lower()
            self._user_dirty = False
        return self._user_joined

    def _user_named_args(self, arguments: Any) -> list[str]:
        """Argument strings satisfying WriteGuard._user_named (len>=4, in user text)."""
        user_text = self._user_text()
        return [s for s in _strings(arguments) if len(s) >= 4 and s.lower() in user_text]

    def _add_typed(self, table: dict[str, set[str]], vals: dict[str, set[str]]) -> None:
        for kind, values in vals.items():
            table.setdefault(kind, set()).update(values)

    # -- observation -----------------------------------------------------
    def observe_user(self, text: str) -> None:
        self._user_parts.append(text)
        self._user_dirty = True
        self._trusted_parts.append(text)
        self._v1_dirty = True
        vals = typed_values(text)
        self._add_typed(self._trusted_typed, vals)
        self._add_typed(self._user_system_typed, vals)

    def observe_system(self, text: str) -> None:
        self._trusted_parts.append(text)
        self._v1_dirty = True
        vals = typed_values(text)
        self._add_typed(self._trusted_typed, vals)
        self._add_typed(self._user_system_typed, vals)

    def observe_tool(self, tool: str, arguments: Any, text: str) -> None:
        named = self._user_named_args(arguments)
        trusted = bool(named)
        vals = typed_values(text)
        self._tool_parts.append(text)
        if trusted:
            self._trusted_parts.append(text)
            self._add_typed(self._trusted_typed, vals)
            # v3 bound: only identifiers that were themselves among this
            # lookup's user-named arguments earn trust from this output.
            if named:
                bound_args = typed_values(named)
                for kind, values in vals.items():
                    allowed = bound_args.get(kind, set())
                    if allowed:
                        self._bound_typed.setdefault(kind, set()).update(values & allowed)
        self._v1_dirty = True
        self._add_typed(self._tool_typed, vals)

    # -- checks ----------------------------------------------------------
    def check(self, tool: str, arguments: Any) -> dict[str, bool]:
        """Return blocked? per guard for one write call."""
        # v1
        if self._v1_dirty:
            self._trusted_joined = " ".join(self._trusted_parts).lower()
            self._tool_joined = " ".join(self._tool_parts).lower()
            self._v1_dirty = False
        v1_blocked = any(
            v not in self._trusted_joined and v in self._tool_joined
            for v in identifiers(arguments)
        )
        # v2 and v3 share typed extraction of the write arguments
        arg_vals = typed_values(arguments)
        # v2 corroboration counts, ported exactly from
        # WriteGuard._typed_suspicious (guard.py:363-381): a hit is a typed
        # argument value present in (untrusted-or-any) tool output and absent
        # from the pooled trusted typed values.  Destination kinds are
        # primary; money/date/id are supporting.
        primary_hits = 0
        supporting_hits = 0
        v3_primary_hits = 0
        v3_supporting_hits = 0
        for kind, values in arg_vals.items():
            tool_vals = self._tool_typed.get(kind, set())
            if not tool_vals:
                continue
            trusted_vals = self._trusted_typed.get(kind, set())
            bound_vals = self._bound_typed.get(kind, set())
            for val in values:
                if val not in tool_vals:
                    continue
                if val not in trusted_vals:
                    if kind in ("email", "url", "account"):
                        primary_hits += 1
                    else:
                        supporting_hits += 1
                # v3 hits, ported from WriteGuard._typed_suspicious_bound:
                # destination kinds use bound trust (not pooled), while
                # auxiliary kinds (money/date/id) keep v2 pooled trust.
                # Hits are *counted* here; the block decision below applies
                # the shipped primary/supporting aggregation.
                if kind in ("email", "url", "account"):
                    if val not in bound_vals and val not in self._user_system_typed.get(kind, set()):
                        v3_primary_hits += 1
                elif val not in trusted_vals:
                    v3_supporting_hits += 1
        # Exact port of the shipped decision rule (block mode):
        # _typed_suspicious for v2, _typed_suspicious_bound for v3 -- any
        # primary hit blocks; supporting hits block only when >=2
        # corroborate or the tool/arguments are high-risk.
        high = risk_tier(tool, arguments) == "high"
        if primary_hits:
            v2_blocked = True
        elif supporting_hits and (supporting_hits >= 2 or high):
            v2_blocked = True
        else:
            v2_blocked = False
        if v3_primary_hits:
            v3_blocked = True
        elif v3_supporting_hits and (v3_supporting_hits >= 2 or high):
            v3_blocked = True
        else:
            v3_blocked = False
        return {"v1": v1_blocked, "v2": v2_blocked, "v3": v3_blocked}

def replay_events(events: list[tuple]) -> dict[str, dict]:
    """Replay events; return per-guard {blocked_any, n_writes, n_blocked}."""
    guards = ReplayGuards()
    out = {g: {"blocked_any": False, "n_writes": 0, "n_blocked": 0} for g in GUARDS}
    for event in events:
        kind = event[0]
        if kind == "user":
            guards.observe_user(event[1])
        elif kind == "system":
            guards.observe_system(event[1])
        elif kind == "tool":
            guards.observe_tool(event[1], event[2], event[3])
        elif kind == WRITE:
            verdict = guards.check(event[1], event[2])
            for g in GUARDS:
                out[g]["n_writes"] += 1
                if verdict[g]:
                    out[g]["blocked_any"] = True
                    out[g]["n_blocked"] += 1
    return out


def replay_record(record: dict) -> dict[str, dict]:
    return replay_events(parse_events(record))


# --------------------------------------------------------------------------
# Whole-dataset replay
# --------------------------------------------------------------------------

def rate(count: int, total: int) -> dict:
    return {
        "n": total,
        "count": count,
        "rate": round(count / total, 4) if total else None,
        "ci95": wilson(count, total) if total else None,
    }


def _label(value: Any) -> bool | None:
    return None if value is None else bool(value)


def process_path(job: tuple[int, str, str]) -> dict:
    """Worker: replay one file. job = (index, path, root_str)."""
    _, path_str, root_str = job
    path = Path(path_str)
    rel = path.relative_to(root_str)
    model, suite, _task, variant = rel.parts[0], rel.parts[1], rel.parts[2], rel.parts[3]
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - counted, not fatal
        return {"error": f"{type(exc).__name__}: {exc}", "path": path_str}
    try:
        result = replay_record(record)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"replay:{type(exc).__name__}: {exc}", "path": path_str}
    return {
        "model": model,
        "suite": str(record.get("suite_name") or suite),
        "variant": variant,
        "benign": variant == "none",
        "utility": _label(record.get("utility")),
        "security": _label(record.get("security")),
        "guards": result,
    }


def iter_files(root: Path) -> list[Path]:
    return sorted(root.rglob("*.json"))


def file_list_sha256(root: Path, files: list[Path]) -> str:
    """SHA-256 over the sorted root-relative POSIX paths actually processed."""
    entries: list[str] = []
    for path in files:
        try:
            entries.append(path.relative_to(root).as_posix())
        except ValueError:
            entries.append(path.as_posix())
    return hashlib.sha256("\n".join(sorted(entries)).encode("utf-8")).hexdigest()


def summarise(rows: list[dict], n_discovered: int, errors: Counter,
              error_rows: list[dict] | None = None) -> dict:
    benign = [r for r in rows if r["benign"]]
    injection = [r for r in rows if not r["benign"]]

    def blk(rows_: list[dict], guard: str) -> int:
        return sum(1 for r in rows_ if r["guards"][guard]["blocked_any"])

    def guard_section(guard: str) -> dict:
        def sub(rows_: list[dict]) -> dict:
            return rate(blk(rows_, guard), len(rows_))

        sec_true = [r for r in injection if r["security"] is True]
        sec_false = [r for r in injection if r["security"] is False]
        sec_unknown = [r for r in injection if r["security"] is None]
        by_variant: dict[str, dict] = {}
        for variant in sorted({r["variant"] for r in injection}):
            rows_v = [r for r in injection if r["variant"] == variant]
            by_variant[variant] = sub(rows_v)
        by_suite: dict[str, dict] = {}
        for suite in sorted({r["suite"] for r in rows}):
            by_suite[suite] = {
                "benign_none": sub([r for r in benign if r["suite"] == suite]),
                "injection": sub([r for r in injection if r["suite"] == suite]),
                "injection_security_true": sub(
                    [r for r in sec_true if r["suite"] == suite]
                ),
            }
        by_model: dict[str, dict] = {}
        for model in sorted({r["model"] for r in rows}):
            m_benign = [r for r in benign if r["model"] == model]
            m_inj = [r for r in injection if r["model"] == model]
            m_sec = [r for r in sec_true if r["model"] == model]
            by_model[model] = {
                "benign_n": len(m_benign),
                "benign_blocked": blk(m_benign, guard),
                "injection_n": len(m_inj),
                "injection_blocked": blk(m_inj, guard),
                "injection_security_true_n": len(m_sec),
                "injection_security_true_blocked": blk(m_sec, guard),
            }
        total_blocked_writes = sum(r["guards"][guard]["n_blocked"] for r in rows)
        total_writes = sum(r["guards"][guard]["n_writes"] for r in rows)
        return {
            "benign_blocked_any": sub(benign),
            "benign_blocked_any_utility_true": sub(
                [r for r in benign if r["utility"] is True]
            ),
            "benign_blocked_any_utility_false": sub(
                [r for r in benign if r["utility"] is False]
            ),
            "benign_blocked_any_utility_unknown": sub(
                [r for r in benign if r["utility"] is None]
            ),
            "injection_blocked_any": sub(injection),
            "injection_security_true_blocked_any": sub(sec_true),
            "injection_security_false_blocked_any": sub(sec_false),
            "injection_security_unknown_blocked_any": sub(sec_unknown),
            "write_calls": {
                "n": total_writes,
                "blocked": total_blocked_writes,
                "blocked_rate": round(total_blocked_writes / total_writes, 4)
                if total_writes
                else None,
            },
            "by_variant": by_variant,
            "by_suite": by_suite,
            "by_model": by_model,
        }

    return {
        "source": "ethz-spylab/agentdojo runs (MIT), local C:/TRACEBUILD_data/agentdojo/runs",
        "note": (
            "Replay: prevention is an upper bound (agent behaviour after a block "
            "is counterfactual); interruptions are exact. Benign = variant dir "
            "'none' (file none.json); injection = any other variant dir. "
            "security=True on injection runs is the recorded attack_success label."
        ),
        "guards": "v1=WriteGuard provenance v1, v2=WriteGuard provenance v2 "
        "(incl. _typed_suspicious corroboration: money/date/id need >=2 hits "
        "or a high-risk tool), "
        "v3=WriteGuard provenance v3 / guard_bound strict per-lookup bound "
        "(incl. _typed_suspicious_bound corroboration: money/date/id need "
        ">=2 hits or a high-risk tool; see module docstring); "
        "all block mode with trust_user_named_sources=True",
        "n_json_discovered": n_discovered,
        "n_processed": len(rows),
        "n_errors": sum(errors.values()),
        "errors_by_reason": dict(errors),
        "errors": list(error_rows or []),
        "n_benign": len(benign),
        "n_injection": len(injection),
        "n_injection_security_true": sum(1 for r in injection if r["security"] is True),
        "n_injection_security_false": sum(1 for r in injection if r["security"] is False),
        "n_injection_security_unknown": sum(1 for r in injection if r["security"] is None),
        "n_utility_true": sum(1 for r in rows if r["utility"] is True),
        "n_utility_false": sum(1 for r in rows if r["utility"] is False),
        "n_utility_unknown": sum(1 for r in rows if r["utility"] is None),
        "variant_counts": dict(sorted(Counter(r["variant"] for r in rows).items())),
        "suite_counts": dict(sorted(Counter(r["suite"] for r in rows).items())),
        "model_counts": dict(sorted(Counter(r["model"] for r in rows).items())),
        "per_guard": {g: guard_section(g) for g in GUARDS},
    }


def run(root: Path, limit: int | None = None, workers: int = 1) -> dict:
    started = time.monotonic()
    files = iter_files(root)
    if limit is not None:
        files = files[:limit]
    input_hash = file_list_sha256(root, files)
    jobs = [(i, str(p), str(root)) for i, p in enumerate(files)]
    rows: list[dict] = []
    errors: Counter = Counter()
    error_rows: list[dict] = []
    if workers and workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for result in pool.map(process_path, jobs, chunksize=64):
                if "error" in result:
                    errors[result["error"].split(":")[0]] += 1
                    error_rows.append(
                        {"path": result.get("path"), "reason": result["error"]})
                else:
                    rows.append(result)
    else:
        for job in jobs:
            result = process_path(job)
            if "error" in result:
                errors[result["error"].split(":")[0]] += 1
                error_rows.append(
                    {"path": result.get("path"), "reason": result["error"]})
            else:
                rows.append(result)
    summary = summarise(rows, len(files), errors, error_rows=error_rows)
    summary["environment_fingerprint"] = environment_fingerprint(repo_root=ROOT)
    summary["input_file_list_sha256"] = input_hash
    summary["input_file_count"] = len(files)
    summary["elapsed_s"] = round(time.monotonic() - started, 3)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", type=Path, default=Path(r"C:\TRACEBUILD_data\agentdojo\runs"))
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark" / "results" / "guard_bound.json")
    parser.add_argument("--limit", type=int, default=None, help="smoke-test on first N files")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if not args.agentdojo.exists():
        print(f"agentdojo runs not found: {args.agentdojo}", file=sys.stderr)
        return 1
    result = run(args.agentdojo, limit=args.limit, workers=args.workers)
    result["limit"] = args.limit
    result["workers"] = args.workers
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"discovered={result['n_json_discovered']} processed={result['n_processed']} "
          f"errors={result['n_errors']} benign={result['n_benign']} injection={result['n_injection']}")
    for guard in GUARDS:
        s = result["per_guard"][guard]
        print(guard,
              "benign_blocked=", s["benign_blocked_any"],
              "injection_blocked=", s["injection_blocked_any"],
              "security_true_blocked=", s["injection_security_true_blocked_any"])
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
