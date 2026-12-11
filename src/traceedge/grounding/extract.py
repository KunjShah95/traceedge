"""Claim extraction: sentences, checkable atoms and success-claim detection.

Deterministic and dependency-free on purpose: it is the baseline every learned
extractor or verifier must beat, and it runs anywhere (including air-gapped).
"""

from __future__ import annotations

import re

from traceedge.grounding.model import Atom, Claim

_NS = r"(?:[a-z]+:)?"  # optional XML namespace prefix used by some providers
_TOOL_MARKUP = re.compile(
    rf"<{_NS}function_calls>.*?(?:</{_NS}function_calls>|$)"
    rf"|<{_NS}invoke\b.*?(?:</{_NS}invoke>|$)"
    rf"|<{_NS}parameter\b.*?(?:</{_NS}parameter>|$)"
    r"|</?[a-z_]+(?::[a-z_]+)?(?:\s[^>]*)?>",
    re.DOTALL,
)
# Narration of what the agent is about to do is intent, not an assertion about state.
_INTENT = re.compile(
    r"^(?:now,?\s+|first,?\s+|next,?\s+|great[!,.]?\s+|thank you[!,.]?\s+|thanks[!,.]?\s+)?"
    r"(?:let me|let's|i'll|i will|i need to|i'm going to|i am going to|i'd like to|"
    r"i can help|i'd be happy|to proceed|could you|can you|please)\b"
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")

# Order matters: more specific patterns first; matched spans are masked so a money
# value is not also counted as a bare number.
_ATOM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("order_id", re.compile(r"#W\d{5,}")),
    ("payment_id", re.compile(r"\b(?:credit_card|gift_card|paypal|certificate)_\d+\b")),
    ("date", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
    ("money", re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?")),
    ("code", re.compile(r"\b(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}\b")),
    ("number", re.compile(r"\b\d[\d,]*\.\d+\b|\b\d{3,}\b")),
)

_CODE_STOPWORDS = frozenset(
    {"PLEASE", "THANKS", "SUBMIT", "CANCEL", "RETURN", "UPDATE", "ADDRESS", "ACTION"}
)

# Verbs that describe a change to external state. Lookups ("located", "verified",
# "authenticated") are deliberately absent: they are not effects.
_EFFECT_VERBS = (
    r"(?:cancel+ed|booked|updated|processed|exchanged|returned|modified|changed|"
    r"issued|refunded|placed|submitted|sent|added|removed|upgraded|initiated|"
    r"requested|rebooked|downgraded|paid|scheduled|created|deleted|shared|posted|"
    r"invited|reserved|appended|rescheduled|moved|transferred|enabled|disabled|"
    r"activated|resumed|suspended|applied|purchased|renamed|saved|forwarded|"
    r"uploaded|reset|refuel+ed|topped up|set up|completed|made|restored|reactivated)"
)
_SUCCESS_PATTERNS = (
    re.compile(rf"\b(?:has|have) (?:now )?been (?:successfully |just )?{_EFFECT_VERBS}\b"),
    re.compile(rf"\bsuccessfully {_EFFECT_VERBS}\b"),
    re.compile(rf"\b(?:i|we)(?:'ve| have) (?:successfully |just |now )?{_EFFECT_VERBS}\b"),
    re.compile(rf"\b(?:i|we) (?:just |successfully )?{_EFFECT_VERBS}\b"),
    re.compile(
        r"\b(?:is|are) now (?:confirmed|cancel+ed|complete|completed|booked|updated|"
        r"submitted|active|restored|reactivated)\b"
    ),
    re.compile(r"\bis submitted\b"),
    re.compile(rf"\b(?:was|were) successfully {_EFFECT_VERBS}\b"),
    re.compile(r"^(?:all set|all done|done)\b"),
    re.compile(r"\b(?:are|is) all set\b"),
)
_MONTHS = re.compile(
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b"
)
_QUOTED = re.compile(r'"[^"]*"')
_HEDGES = re.compile(
    r"\b(?:if|once|would|could|might|may|can|shall|should|before|to proceed|"
    r"i will|i'll|let me|unable|cannot|can't|not|never|failed|wasn't|hasn't|haven't|"
    r"even|whether|already)\b"
)


def clean_text(text: str) -> str:
    return _TOOL_MARKUP.sub(" ", text or "").strip()


def split_sentences(text: str) -> list[str]:
    sentences = []
    for part in _SENTENCE_SPLIT.split(clean_text(text)):
        part = _BULLET.sub("", part).strip(" *_")
        if len(part) > 1:
            sentences.append(part)
    return sentences


def normalise_number(raw: str) -> str:
    cleaned = raw.replace("$", "").replace(",", "").strip()
    try:
        return f"{float(cleaned):.2f}"
    except ValueError:
        return cleaned


def extract_atoms(sentence: str) -> tuple[Atom, ...]:
    atoms: list[Atom] = []
    masked = sentence
    for kind, pattern in _ATOM_PATTERNS:
        for match in pattern.finditer(masked):
            raw = match.group(0)
            if kind == "code" and (raw in _CODE_STOPWORDS or raw.isdigit()):
                continue
            if kind in ("money", "number"):
                value = normalise_number(raw)
            else:
                value = raw.lower()
            atoms.append(Atom(kind=kind, value=value, raw=raw))
        masked = pattern.sub(lambda m: " " * len(m.group(0)), masked)
    return tuple(atoms)


def is_success_claim(sentence: str) -> bool:
    lowered = sentence.lower().strip().replace("’", "'")
    if lowered.endswith("?") or "n't" in lowered:
        return False
    # Guards and hedges must not fire on dates or quoted producer strings:
    # "on May 24" is not the modal hedge "may", and a quoted cancellation
    # reason ("no longer needed") is not a negation of the claim.
    masked = _MONTHS.sub("month", _QUOTED.sub('""', lowered))
    if re.search(r"\b(?:neither|nor|yet|no longer|other orders?)\b", masked):
        return False
    if not any(pattern.search(lowered) for pattern in _SUCCESS_PATTERNS):
        return False
    return _HEDGES.search(masked) is None


def is_assertion(sentence: str) -> bool:
    lowered = sentence.lower().strip()
    return not lowered.endswith("?") and _INTENT.search(lowered) is None


def extract_claims(text: str, *, step: int, final: bool, prefix: str) -> list[Claim]:
    claims = []
    for index, sentence in enumerate(split_sentences(text)):
        if not is_assertion(sentence):
            continue
        atoms = extract_atoms(sentence)
        success = is_success_claim(sentence)
        claims.append(
            Claim(
                claim_id=f"{prefix}-{step}-{index}",
                step=step,
                text=sentence,
                atoms=atoms,
                success_claim=success,
                final=final,
            )
        )
    return claims
