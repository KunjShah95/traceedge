from __future__ import annotations

import hashlib
import hmac
import re
import warnings
from typing import Any

# Deny-by-default detectors. Anything matching a pattern is replaced by an
# HMAC fingerprint so the value cannot be recovered from the trace.
PATTERNS: dict[str, re.Pattern[str]] = {
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "jwt": re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    "api_key": re.compile(
        r"(?i)(sk-[A-Za-z0-9_-]{12,}|api[_-]?key\s*[:=]\s*\S{8,})"
    ),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    # Case-insensitive (lowercase IBANs were missed). Compact form is
    # 15-34 chars total (4-char country/check prefix + 11-30), so short
    # IBANs such as Norway's (15) match. Spaced form is groups of four
    # with an optional final partial group of 1-3 chars (GB29 NWBK ...
    # 9268 19, NO93 8601 1117 947), which the old {4}-only groups truncated.
    "iban": re.compile(
        r"(?i)\b[A-Z]{2}\d{2}(?:[A-Z0-9]{11,30}|(?: [A-Z0-9]{4}){2,7}(?: [A-Z0-9]{1,3})?)\b"
    ),
    "card": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    "phone": re.compile(r"(?:\+?\d[\d -]{8,}\d)"),
}

DEV_KEY = "dev-key"
MAX_DEPTH = 64


def fingerprint(value: str, key: str) -> str:
    digest = hmac.new(key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:16]


def redact_value(value: Any, key: str = DEV_KEY) -> Any:
    if not isinstance(value, str) or value.startswith("redacted:"):
        return value
    for kind, pattern in PATTERNS.items():
        if pattern.search(value):
            return f"redacted:{kind}:{fingerprint(value, key)}"
    return value


def _redact(payload: Any, key: str, depth: int) -> Any:
    if depth <= 0:
        return "redacted:max-depth"
    if isinstance(payload, dict):
        # Keys can carry secrets too; redact them with the values.
        return {
            redact_value(str(k), key): _redact(v, key, depth - 1)
            for k, v in payload.items()
        }
    if isinstance(payload, (list, tuple)):
        return [_redact(v, key, depth - 1) for v in payload]
    return redact_value(payload, key)


def redact_payload(payload: Any, key: str = DEV_KEY) -> Any:
    if key == DEV_KEY:
        warnings.warn(
            "redaction is using the public development key; pass a secret key "
            "before storing or sharing traces",
            RuntimeWarning,
            stacklevel=2,
        )
    return _redact(payload, key, MAX_DEPTH)
