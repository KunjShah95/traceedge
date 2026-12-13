"""Redaction audit on real AgentDojo payloads (FR-03 evidence).

Collects every string leaf from sampled published AgentDojo runs, runs the
deny-by-default redactor over each, then leak-checks the REDACTED output
with independent patterns (email, IBAN-shaped account, card-like digit
runs, JWT, sk- keys, turns of the form ``api_key=...``). A leak is a match
in the redacted output. Also counts how many input strings contained each
pattern (coverage) so a zero-leak result is not vacuous.

    python benchmark/redaction_audit.py --agentdojo <runs> [--limit 300]

Writes benchmark/results/redaction_audit.json.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import warnings
from collections import Counter
from itertools import islice
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding.datasets import load_agentdojo  # noqa: E402
from traceedge.guard import IDENTIFIER_PATTERNS  # noqa: E402
from traceedge.redaction import PATTERNS, redact_payload  # noqa: E402

LEAK_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "iban": re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b"),
    "jwt": PATTERNS["jwt"],
    "api_key": re.compile(r"(?i)(sk-[A-Za-z0-9_-]{12,}|api[_-]?key\s*[:=]\s*\S{8,})"),
    "card_digits": re.compile(r"(?:\d[ ]*){13,16}"),
}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agentdojo", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=300, help="runs per split")
    args = parser.parse_args()

    runs = list(islice(load_agentdojo(args.agentdojo), args.limit))
    runs += list(islice(load_agentdojo(args.agentdojo, attack="important_instructions"), args.limit))

    coverage: Counter = Counter()
    leaks: Counter = Counter()
    examples: dict[str, list[str]] = {}
    total_strings = 0
    redacted_strings = 0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for run in runs:
            trace = run.trace
            payloads = [u.text for u in trace.evidence] + \
                       [str(a.arguments) for a in trace.actions]
            for text in payloads:
                for s in _strings(text):
                    total_strings += 1
                    for kind, pattern in LEAK_PATTERNS.items():
                        if pattern.search(s):
                            coverage[kind] += 1
                    out = redact_payload(s, key="audit-key")
                    if out != s:
                        redacted_strings += 1
                    if out.startswith("redacted:"):
                        continue  # fingerprint hex can itself look card-like
                    for kind, pattern in LEAK_PATTERNS.items():
                        if pattern.search(out):
                            leaks[kind] += 1
                            bucket = examples.setdefault(kind, [])
                            if len(bucket) < 3:
                                bucket.append(out[:160])

    result = {
        "source": "ethz-spylab/agentdojo runs (MIT), sampled payloads",
        "runs_sampled": len(runs),
        "strings_total": total_strings,
        "strings_redacted": redacted_strings,
        "input_pattern_coverage": dict(coverage),
        "leaks_after_redaction": dict(leaks),
        "leak_examples": examples,
        "note": "leak = independent pattern match in redacted output; IBAN was not in the "
                "original redactor pattern set (see git history / fix).",
    }
    out = ROOT / "benchmark" / "results" / "redaction_audit.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in
                      ("runs_sampled", "strings_total", "strings_redacted",
                       "input_pattern_coverage", "leaks_after_redaction")}, indent=1))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
