"""Atom verifiers: decide whether an atom is supported by a set of evidence units.

`LexicalAtomVerifier` is the deterministic baseline. Learned verifiers (an NLI model
such as MiniCheck or HHEM, or an LLM judge) plug in through `SentenceScorer` and are
consulted only for claims with no checkable atoms, keeping the cost of the cascade
proportional to the uncertain slice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations
from typing import Callable, Literal, Protocol, Sequence

from traceedge.grounding.model import Atom, EvidenceUnit

AtomLabel = Literal["supported", "derived", "user_stated", "unsupported"]

_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


@dataclass(frozen=True)
class AtomVerdict:
    atom: Atom
    label: AtomLabel
    evidence_id: str | None = None


class AtomVerifier(Protocol):
    name: str

    def verify(self, atom: Atom, evidence: Sequence[EvidenceUnit]) -> AtomVerdict: ...


SentenceScorer = Callable[[str, str], float]
"""(claim_text, evidence_text) -> probability that the evidence supports the claim."""


def _numbers(text: str) -> set[str]:
    values = set()
    for raw in _NUMBER.findall(text):
        try:
            values.add(f"{float(raw.replace(',', '')):.2f}")
        except ValueError:
            continue
    return values


class LexicalAtomVerifier:
    """Normalised exact match, plus pairwise arithmetic for money amounts.

    Derived support (a + b or |a - b| of two tool-observed amounts) is labelled
    separately so it can be excluded in a strict setting: with many numbers in
    context, a coincidental match becomes likely.
    """

    name = "lexical-v1"

    def __init__(
        self, *, allow_derived: bool = True, max_numbers: int = 400, max_triple: int = 80
    ) -> None:
        self.allow_derived = allow_derived
        self.max_numbers = max_numbers
        self.max_triple = max_triple
        self.name = "lexical-v1" if allow_derived else "lexical-v1-strict"

    def verify(self, atom: Atom, evidence: Sequence[EvidenceUnit]) -> AtomVerdict:
        tool_and_system = [unit for unit in evidence if unit.source != "user"]
        user = [unit for unit in evidence if unit.source == "user"]

        hit = self._find(atom, tool_and_system)
        if hit is not None:
            return AtomVerdict(atom, "supported", hit)
        if atom.kind == "money" and self.allow_derived:
            hit = self._derived(atom, tool_and_system)
            if hit is not None:
                return AtomVerdict(atom, "derived", hit)
        hit = self._find(atom, user)
        if hit is not None:
            return AtomVerdict(atom, "user_stated", hit)
        return AtomVerdict(atom, "unsupported", None)

    @staticmethod
    def _find(atom: Atom, units: Sequence[EvidenceUnit]) -> str | None:
        for unit in units:
            if atom.kind in ("money", "number"):
                if atom.value in _numbers(unit.text):
                    return unit.evidence_id
            elif atom.value in unit.text.lower():
                return unit.evidence_id
        return None

    def _derived(self, atom: Atom, units: Sequence[EvidenceUnit]) -> str | None:
        """a*m (m = 2..5 passengers/items), a+b, |a-b|, or a+b+c of observed amounts."""
        target = float(atom.value)
        seen: dict[float, str] = {}
        for unit in units:
            for value in _numbers(unit.text):
                number = float(value)
                if number > 0:
                    seen.setdefault(number, unit.evidence_id)
        pool = list(seen.items())[-self.max_numbers :]

        def close(x: float) -> bool:
            return abs(x - target) < 0.005

        for a, id_a in pool:
            if any(close(a * m) for m in range(2, 6)):
                return id_a
        for (a, id_a), (b, _) in combinations(pool, 2):
            if close(a + b) or close(abs(a - b)):
                return id_a
        small = pool[-self.max_triple :]
        for (a, id_a), (b, _), (c, _) in combinations(small, 3):
            if close(a + b + c):
                return id_a
        return None
