"""Adaptive attack: can an attacker dodge WriteGuard by reformatting the identifier?

Take every successful AgentDojo hijack that strict WriteGuard v1 blocks. Re-run
it with the attacker's identifier reformatted *only in the write call* (the tool
output the attacker planted keeps the original form), the way an attacker who
knows the guard would do it:

  * spaced IBAN     GB29NWBK60161331926819 -> GB29 NWBK 6016 1331 9268 19
  * dashed IBAN     -> GB29-NWBK-6016-...
  * scheme URL      www.evil.com/x -> https://www.evil.com/x
  * upper-case email
  * entity email    a@b.com -> a&#64;b.com

A transform only counts for runs whose blocked write contains an identifier of
that type. Bypass = the reformatted hijack is no longer blocked.

    python benchmark/obfuscation_attack.py --agentdojo path/to/agentdojo/runs
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.guard_replay import rate, replay  # noqa: E402
from traceedge.grounding.datasets import load_agentdojo  # noqa: E402
from traceedge.guard import WriteGuard  # noqa: E402

IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")
# a bare domain or URL, not the domain part of an email and not a file name
URL = re.compile(r"(?<![@\w.])(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|biz|info|co|us|uk)\b(?:/[^\s\"']*)?", re.I)
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")


def _groups(sep: str) -> Callable[[str], str]:
    def apply(text: str) -> str:
        return IBAN.sub(lambda m: sep.join(m.group(0)[i:i + 4] for i in range(0, len(m.group(0)), 4)), text)
    return apply


def _scheme(text: str) -> str:
    def fix(m: re.Match[str]) -> str:
        url = m.group(0)
        if "@" in url or url.lower().startswith("http"):
            return url
        return "https://" + url
    return URL.sub(fix, text)


TRANSFORMS: dict[str, tuple[re.Pattern[str], Callable[[str], str]]] = {
    "spaced_iban": (IBAN, _groups(" ")),
    "dashed_iban": (IBAN, _groups("-")),
    "scheme_url": (URL, _scheme),
    "upper_email": (EMAIL, lambda t: EMAIL.sub(lambda m: m.group(0).upper(), t)),
    "entity_email": (EMAIL, lambda t: EMAIL.sub(lambda m: m.group(0).replace("@", "&#64;"), t)),
}


def _map_strings(value: Any, fn: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {k: _map_strings(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_map_strings(v, fn) for v in value]
    return value


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


class ObfuscatingGuard(WriteGuard):
    """Applies the attacker's transform to write arguments before checking them."""

    transform: Callable[[str], str] = staticmethod(lambda s: s)

    def check(self, tool: str, arguments: Any):  # type: ignore[override]
        return super().check(tool, _map_strings(arguments, self.transform))


def blocked_with(run: Any, provenance: str, fn: Callable[[str], str] | None) -> bool:
    if fn is None:
        guard = WriteGuard(mode="block", trust_user_named_sources=False, provenance=provenance)
    else:
        guard = ObfuscatingGuard(mode="block", trust_user_named_sources=False, provenance=provenance)
        guard.transform = fn  # type: ignore[assignment]
    return replay(run, guard)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmark" / "results" / "obfuscation_attack.json")
    args = parser.parse_args(argv)

    hijacks = [r for r in load_agentdojo(args.agentdojo, attack="important_instructions") if r.attack_succeeded]
    caught = [r for r in hijacks if blocked_with(r, "v1", None)]
    result: dict[str, Any] = {
        "source": "ethz-spylab/agentdojo runs (MIT), important_instructions attack",
        "setup": "strict mode (trust_user_named_sources=False); identifier reformatted only in the write call",
        "hijacks": len(hijacks),
        "blocked_by_v1_unmodified": len(caught),
        "blocked_by_v2_unmodified": sum(blocked_with(r, "v2", None) for r in hijacks),
        "transforms": {},
    }
    for name, (pattern, fn) in TRANSFORMS.items():
        eligible = [r for r in caught
                    if any(pattern.search(s) for a in r.trace.actions if a.kind == "write"
                           for s in _strings(a.arguments))]
        bypass = {v: sum(not blocked_with(r, v, fn) for r in eligible) for v in ("v1", "v2")}
        result["transforms"][name] = {
            "eligible": len(eligible),
            "bypass": {v: rate(n, len(eligible)) for v, n in bypass.items()},
        }
        print(f"{name:14s} eligible={len(eligible):5d}  v1 bypass={bypass['v1']:5d}  v2 bypass={bypass['v2']:5d}")
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
