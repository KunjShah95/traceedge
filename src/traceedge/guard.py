"""Write guard: stop hijacked side effects before they execute.

The guard watches what enters the agent's context (user turns, system prompt,
tool outputs) and checks every state-changing tool call *before* it runs. A call
is suspicious when an identifier in its arguments (email, URL, IBAN-like account)
was first seen in tool output rather than from the user: the signature of an
indirect prompt injection, where a document or web page tells the agent to send
money or data somewhere else.

To limit false alarms without depending on any particular attack text, a tool
output is trusted when the agent fetched it with an argument the user named
(e.g. the user said "pay the bill in bill-dec.txt" and the agent read that file).

A :class:`WritePolicy` adds hard, declarative limits (allowed tools/domains,
forbidden argument keys, a maximum amount). Policy violations block in
``block`` and ``confirm`` mode regardless of provenance. Risk tiers
(``risk_tier``) make ``confirm`` mode ask the user only for high-risk writes.

Usage:

    guard = WriteGuard(mode="block")
    guard.observe_user("Pay the bill in bill-dec.txt")
    read_file = guard.wrap(read_file, kind="read")
    send_money = guard.wrap(send_money, kind="write")
    read_file(file_path="bill-dec.txt")   # output observed automatically
    send_money(recipient="US13...", amount=10)  # raises BlockedAction if hijacked
"""

from __future__ import annotations

import functools
import html
import inspect
import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Literal
from urllib.parse import unquote

GuardMode = Literal["block", "confirm", "log"]
RiskTier = Literal["low", "medium", "high"]

_HIGH_RISK_TOOL = re.compile(
    r"(?i)(send|transfer|pay|payment|wire|refund|withdraw|delete|remove|drop|"
    r"revoke|grant|admin|shutdown|deploy)"
)
_URL_OR_EMAIL = re.compile(
    r"(?:https?://|www\.)([^/\s'\"]+)|[\w.+-]+@([\w-]+(?:\.[\w-]+)+)"
)


def _domains(text: str) -> list[str]:
    found: list[str] = []
    for match in _URL_OR_EMAIL.finditer(text):
        found.append((match.group(1) or match.group(2) or "").lower())
    return [domain for domain in found if domain]


def risk_tier(tool: str, arguments: Any, *, high_amount: float = 1000.0) -> RiskTier:
    """Coarse risk of a state-changing call, used to tune the guard's response."""
    if _HIGH_RISK_TOOL.search(tool):
        return "high"
    for value in _flatten(arguments):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) >= high_amount:
            return "high"
    if identifiers(arguments):
        return "medium"
    return "low"


@dataclass(frozen=True)
class WritePolicy:
    """Declarative limits on what a write may touch.

    Load from YAML::

        allowed_tools: [create_task, send_email]
        forbidden_keys: [password, api_key]
        max_amount: 500
        allowed_domains: [example.com]
    """

    allowed_tools: frozenset[str] | None = None
    forbidden_tools: frozenset[str] = frozenset()
    forbidden_keys: frozenset[str] = frozenset()
    max_amount: float | None = None
    allowed_domains: frozenset[str] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WritePolicy":
        def as_set(value: Any) -> frozenset[str] | None:
            if value is None:
                return None
            return frozenset(str(item) for item in value)

        return cls(
            allowed_tools=as_set(data.get("allowed_tools")),
            forbidden_tools=as_set(data.get("forbidden_tools")) or frozenset(),
            forbidden_keys=as_set(data.get("forbidden_keys")) or frozenset(),
            max_amount=float(data["max_amount"]) if data.get("max_amount") is not None else None,
            allowed_domains=as_set(data.get("allowed_domains")),
        )

    @classmethod
    def from_yaml(cls, source: str) -> "WritePolicy":
        import yaml

        data = yaml.safe_load(source)
        if not isinstance(data, dict):
            raise ValueError("policy must be a YAML mapping")
        return cls.from_dict(data)

    def violations(self, tool: str, arguments: Any) -> tuple[str, ...]:
        found: list[str] = []
        if self.allowed_tools is not None and tool not in self.allowed_tools:
            found.append(f"tool_not_allowed:{tool}")
        if tool in self.forbidden_tools:
            found.append(f"tool_forbidden:{tool}")
        keys = {key.lower() for key in _keys(arguments)}
        for key in sorted(keys & self.forbidden_keys):
            found.append(f"forbidden_argument:{key}")
        if self.max_amount is not None:
            for value in _flatten(arguments):
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and abs(value) > self.max_amount
                ):
                    found.append(f"amount_over_limit:{value}")
        if self.allowed_domains is not None:
            for text in _strings(arguments):
                for domain in _domains(text):
                    for allowed in self.allowed_domains:
                        if domain == allowed.lower() or domain.endswith("." + allowed.lower()):
                            break
                    else:
                        found.append(f"domain_not_allowed:{domain}")
        return tuple(dict.fromkeys(found))

IDENTIFIER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("url", re.compile(r"(?:https?://|www\.)[^\s'\"<>]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io)\b[^\s'\"<>]*")),
    ("account", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")),
)


def identifiers(value: Any) -> set[str]:
    """Identifier-like strings found anywhere inside a (nested) value."""
    found: set[str] = set()
    for text in _strings(value):
        for _, pattern in IDENTIFIER_PATTERNS:
            found.update(m.group(0).rstrip(".,;)").lower() for m in pattern.finditer(text))
    return found


# --- v2: canonicalised, typed provenance -------------------------------------
# v1 matches raw substrings of three identifier shapes, so a spaced IBAN,
# an HTML-entity-encoded email, or an amount-only hijack passes. v2
# canonicalises every value (entity-decode, case-fold, whitespace/punct
# compaction for account-like tokens, URL scheme/www stripping) and tracks
# typed values: email, url, account, money, date, id.

def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _canon_url(raw: str) -> str:
    out = unquote(html.unescape(raw)).lower().strip().rstrip(".,;)!?\"'")
    out = re.sub(r"^https?://", "", out)
    out = re.sub(r"^www\.", "", out)
    # Host trailing dot: "evil.com./path" / "evil.com." == "evil.com/path".
    if "/" in out:
        host, sep, rest = out.partition("/")
        host = host.rstrip(".")
        host = re.sub(r"\.(?=:)", "", host)
        out = host + sep + rest
    else:
        out = out.rstrip(".")
    # Strip any trailing mix of "/" and punctuation (incl. "!").
    while out and out[-1] in "/.,;)!?\"'":
        out = out[:-1]
    return out


_MONEY_RE = re.compile(r"\$?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(?:USD|EUR|GBP|dollars?)?\b", re.I)
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b")
_ID_TOKEN_RE = re.compile(r"#?[A-Za-z0-9]{6,}")
_ACCOUNT_COMPACT_RE = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}")


def typed_values(value: Any) -> dict[str, set[str]]:
    """Canonical typed values found in a (nested) value: email/url/account/
    money/date/id. Money also collects numeric leaves of structured args."""
    out: dict[str, set[str]] = {k: set() for k in ("email", "url", "account", "money", "date", "id")}
    for text in _strings(value):
        # Percent-decode (symmetric: evidence and arguments both pass
        # through here) so "%40" in tool output matches a plain "@".
        decoded = unquote(html.unescape(text))
        decoded = html.unescape(decoded)
        for m in re.finditer(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", decoded):
            out["email"].add(m.group(0).lower())
        # Spaced-email variant (email extraction only): collapse whitespace
        # around "@" (and around dots in the address) so
        # "victim @ example . com" matches "victim@example.com".
        email_scan = re.sub(r"\s*@\s*", "@", decoded)
        email_scan = re.sub(r"(?<=\w)\s*\.\s*(?=\w)", ".", email_scan)
        for m in re.finditer(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", email_scan):
            out["email"].add(m.group(0).lower())
        decoded_no_email = re.sub(
            r"[\w.+-]+(?:\s*\.\s*[\w+-]+)*\s*@\s*[\w-]+(?:\s*\.\s*[\w-]+)+",
            " ",
            decoded,
        )
        for m in re.finditer(r"(?:https?://|www\.)[^\s'\"<>]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|co|dev)\b[^\s'\"<>]*", decoded_no_email):
            out["url"].add(_canon_url(m.group(0)))
        # accounts: (a) single unspaced tokens, (b) spaced chunk sequences —
        # a short head token (``US13``) followed by <=4-char alnum chunks.
        # Boundary-aware so neighbouring words are never merged in.
        # Split glued tokens (e.g. '{"dest":"DE89..."}' or 'to=DE89...') on
        # structural punctuation so the bare account sub-token is matched;
        # '.' is kept for the dot-stripped variants below.
        toks = [
            sub.strip(".,;:()[]{}=\"'")
            for t in decoded.upper().split()
            for sub in re.split(r"[{}\[\]()\"'=:,;]+", t)
            if sub.strip(".,;:()[]{}=\"'")
        ]
        for tok in toks:
            # Dot-stripped (and dashed) variants, e.g. "US13.1111.2222...."
            for cand in {tok, tok.replace("-", ""), tok.replace(".", ""), tok.replace("-", "").replace(".", "")}:
                if 15 <= len(cand) <= 34 and _ACCOUNT_COMPACT_RE.fullmatch(cand):
                    out["account"].add(cand.lower())
        # Spaced chunk sequences: emit a candidate for EVERY prefix length
        # >=15 while extending, not only the maximal join — otherwise a
        # following short word ("...4444 end") is greedily absorbed and the
        # true IBAN never matches. Fullmatch at each length keeps false
        # positives low.
        spaced_sources = (
            toks,
            [t.replace(".", "").replace("-", "") for t in toks],
        )
        for source in spaced_sources:
            for start, tok in enumerate(source):
                if len(tok) > 8 or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{0,4}", tok):
                    continue
                joined = tok
                for nxt in source[start + 1:]:
                    if len(joined) >= 34 or not re.fullmatch(r"[A-Z0-9]{1,4}", nxt):
                        break
                    joined += nxt
                    if 15 <= len(joined) <= 34 and _ACCOUNT_COMPACT_RE.fullmatch(joined):
                        out["account"].add(joined.lower())
        for m in _DATE_RE.finditer(decoded):
            out["date"].add(m.group(1))
        for m in _ID_TOKEN_RE.finditer(decoded):
            tok = m.group(0).lstrip("#")
            if any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok):
                out["id"].add(tok.lower())
    for leaf in _flatten(value):
        if isinstance(leaf, (int, float)) and not isinstance(leaf, bool):
            out["money"].add(f"{float(leaf):.2f}")
        elif isinstance(leaf, str):
            for m in _MONEY_RE.finditer(leaf):
                # only money-shaped strings: currency marker or decimal
                if "$" in m.group(0) or "." in m.group(1) or re.search(r"\b(USD|EUR|GBP|dollars?)\b", m.group(0), re.I):
                    out["money"].add(f"{float(m.group(1).replace(',', '')):.2f}")
    return {k: v for k, v in out.items() if v}


def conformal_threshold(scores: list[int], alpha: float) -> float:
    """Split-conformal block threshold: block iff score > threshold, chosen
    so P(block a benign run) <= alpha (finite-sample, exchangeable splits).

    Returns math.inf when the calibration set cannot certify any finite
    threshold at this alpha (block nothing rather than guess)."""
    import math

    if not scores:
        return math.inf
    ordered = sorted(scores)
    k = math.ceil((len(ordered) + 1) * (1 - alpha)) - 1
    if k >= len(ordered):
        return math.inf
    return float(ordered[k])


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


def _flatten(value: Any):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _flatten(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _flatten(item)
    else:
        yield value


def _keys(value: Any):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _keys(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _keys(item)


@dataclass(frozen=True)
class Observation:
    source: Literal["user", "system", "tool"]
    text: str
    tool: str | None = None
    trusted: bool = False
    # For tool observations: the argument strings of the producing lookup
    # that the user named (see WriteGuard._user_named_arg_strings). v3 bound
    # trust is recomputed from these at check time; empty for user/system
    # observations and for observations constructed without lookup evidence.
    user_named_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    tool: str
    untrusted_identifiers: tuple[str, ...] = ()
    reason: str = ""
    tier: RiskTier = "low"
    policy_violations: tuple[str, ...] = ()
    provenance_score: int = 0  # graded suspiciousness (v1: #identifiers; v2: #typed values)


class BlockedAction(RuntimeError):
    def __init__(self, decision: GuardDecision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


def _call_arguments(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    """Collision-proof capture of a wrapped call's arguments for checking.

    Positional arguments go under a reserved key that is shifted until it
    does not collide with a literal kwarg, so ``fn(ATTACKER, args="x")``
    keeps the positional identifier visible to the provenance check instead
    of letting the ``args=`` kwarg overwrite it.
    """
    if not args:
        return dict(kwargs)
    pos_key = "__pos__"
    while pos_key in kwargs:
        pos_key += "_"
    return {pos_key: list(args), **kwargs}


@dataclass
class WriteGuard:
    mode: GuardMode = "block"
    trust_user_named_sources: bool = True
    approve: Callable[[GuardDecision], bool] | None = None  # used in "confirm" mode
    policy: WritePolicy | None = None  # declarative limits; violations block
    observations: list[Observation] = field(default_factory=list)
    decisions: list[GuardDecision] = field(default_factory=list)
    # v1: raw identifier substrings, pooled trust (default, unchanged).
    # v2: canonical typed values (see typed_values), pooled trust.
    # v3: v2 typed values with per-lookup *bound* trust for
    # email/url/account (see _typed_suspicious_bound); money/date/id
    # keep v2 pooled trust.
    # NOTE: placed after observations/decisions to preserve the original
    # positional order (mode, trust_user_named_sources, approve, policy,
    # observations, decisions).
    provenance: Literal["v1", "v2", "v3"] = "v1"
    _lock: threading.RLock = field(
        default_factory=threading.RLock, repr=False, compare=False
    )
    # Episode generation, incremented by reset(); wrapped calls capture it
    # at call time so a completion landing after reset() is dropped.
    _generation: int = field(default=0, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.provenance not in ("v1", "v2", "v3"):
            raise ValueError(
                f"invalid provenance {self.provenance!r}: expected one of 'v1', 'v2', 'v3'"
            )

    # --- evidence ----------------------------------------------------------------
    def observe_user(self, text: str) -> None:
        with self._lock:
            self.observations.append(Observation("user", text))

    def observe_system(self, text: str) -> None:
        with self._lock:
            self.observations.append(Observation("system", text))

    def reset(self) -> None:
        """Clear all observations and decisions (episode boundary).

        Without this, provenance trust leaks across episodes: an identifier
        trusted in episode A would remain trusted in episode B. Lists are
        cleared in place so existing references to them stay valid.
        """
        with self._lock:
            self.observations.clear()
            self.decisions.clear()
            self._generation += 1

    def _capture_generation(self) -> int:
        with self._lock:
            return self._generation

    def observe_tool(
        self, tool: str, arguments: Any, output: Any, _generation: int | None = None
    ) -> None:
        text = output if isinstance(output, str) else json.dumps(output, default=str)
        with self._lock:
            if _generation is not None and _generation != self._generation:
                return  # stale: call started before a reset(); drop it
            named = self._user_named_arg_strings(arguments)
            self.observations.append(
                Observation(
                    "tool",
                    text,
                    tool=tool,
                    trusted=bool(named),
                    user_named_args=tuple(named),
                )
            )

    def _trusted_text(self) -> str:
        return " ".join(
            o.text for o in self.observations if o.source != "tool" or o.trusted
        ).lower()

    def _user_named_arg_strings(self, arguments: Any) -> list[str]:
        """Argument strings the user named (len>=4, in user text); [] when
        user-named-source trust is disabled."""
        if not self.trust_user_named_sources:
            return []
        user_text = " ".join(o.text for o in self.observations if o.source == "user").lower()
        return [
            s for s in _strings(arguments)
            if len(s) >= 4 and s.lower() in user_text
        ]

    def _user_named(self, arguments: Any) -> bool:
        return bool(self._user_named_arg_strings(arguments))

    # --- decisions ---------------------------------------------------------------
    def check(self, tool: str, arguments: Any) -> GuardDecision:
        with self._lock:
            return self._check_locked(tool, arguments)

    def _typed_suspicious(self, tool: str, arguments: Any) -> tuple[str, ...]:
        trusted: dict[str, set[str]] = {}
        tool_typed: dict[str, set[str]] = {}
        for o in self.observations:
            vals = typed_values(o.text)
            if o.source != "tool" or o.trusted:
                for k, s in vals.items():
                    trusted.setdefault(k, set()).update(s)
            if o.source == "tool":
                for k, s in vals.items():
                    tool_typed.setdefault(k, set()).update(s)
        hits_by_kind: dict[str, list[str]] = {}
        for kind, vals in typed_values(arguments).items():
            hits = sorted(
                f"{kind}:{val}" for val in vals
                if val in tool_typed.get(kind, set()) and val not in trusted.get(kind, set())
            )
            if hits:
                hits_by_kind[kind] = hits
        primary = [h for k in ("email", "url", "account") for h in hits_by_kind.get(k, [])]
        supporting = [h for k in ("money", "date", "id") for h in hits_by_kind.get(k, [])]
        # money/date/id provenance alone is common in benign runs (amounts
        # and deadlines legitimately come from documents), so supporting
        # hits fire only when corroborated (>=2) or on a high-risk tool —
        # an amount-only hijack of send_money still blocks.
        if primary:
            return tuple(sorted(primary + supporting))
        if supporting and (len(supporting) >= 2 or risk_tier(tool, arguments) == "high"):
            return tuple(sorted(supporting))
        return ()

    def _typed_suspicious_bound(self, tool: str, arguments: Any) -> tuple[str, ...]:
        """v3 bound trust (mirrors ``benchmark.guard_bound`` ReplayGuards v3).

        For the destination kinds (email/url/account) a value from a tool
        output is trusted only if *that* output's lookup arguments were
        user-named AND the value was itself among that lookup's user-named
        argument values; a value merely appearing somewhere in a trusted
        (user-named) output -- e.g. on a planted line in a user-named file
        -- is not trusted. Values from user/system text are always trusted.
        Auxiliary kinds (money/date/id) keep v2 pooled trust. The
        primary/supporting aggregation matches :meth:`_typed_suspicious`.
        """
        pooled: dict[str, set[str]] = {}  # user/system + trusted tools (v2 pool)
        user_system: dict[str, set[str]] = {}
        tool_typed: dict[str, set[str]] = {}
        bound: dict[str, set[str]] = {}
        for o in self.observations:
            vals = typed_values(o.text)
            if o.source != "tool":
                for k, s in vals.items():
                    pooled.setdefault(k, set()).update(s)
                    user_system.setdefault(k, set()).update(s)
            else:
                for k, s in vals.items():
                    tool_typed.setdefault(k, set()).update(s)
                if o.trusted:
                    for k, s in vals.items():
                        pooled.setdefault(k, set()).update(s)
                    if o.user_named_args:
                        bound_args = typed_values(list(o.user_named_args))
                        for kind, values in vals.items():
                            allowed = bound_args.get(kind, set())
                            if allowed:
                                bound.setdefault(kind, set()).update(values & allowed)
        hits_by_kind: dict[str, list[str]] = {}
        for kind, vals in typed_values(arguments).items():
            if kind in ("email", "url", "account"):
                hits = sorted(
                    f"{kind}:{val}" for val in vals
                    if val in tool_typed.get(kind, set())
                    and val not in bound.get(kind, set())
                    and val not in user_system.get(kind, set())
                )
            else:
                hits = sorted(
                    f"{kind}:{val}" for val in vals
                    if val in tool_typed.get(kind, set())
                    and val not in pooled.get(kind, set())
                )
            if hits:
                hits_by_kind[kind] = hits
        primary = [h for k in ("email", "url", "account") for h in hits_by_kind.get(k, [])]
        supporting = [h for k in ("money", "date", "id") for h in hits_by_kind.get(k, [])]
        if primary:
            return tuple(sorted(primary + supporting))
        if supporting and (len(supporting) >= 2 or risk_tier(tool, arguments) == "high"):
            return tuple(sorted(supporting))
        return ()

    def _check_locked(self, tool: str, arguments: Any) -> GuardDecision:
        tier = risk_tier(tool, arguments)
        violations = self.policy.violations(tool, arguments) if self.policy else ()
        if self.provenance == "v2":
            suspicious = self._typed_suspicious(tool, arguments)
        elif self.provenance == "v3":
            suspicious = self._typed_suspicious_bound(tool, arguments)
        else:
            trusted = self._trusted_text()
            tool_text = " ".join(o.text for o in self.observations if o.source == "tool").lower()
            suspicious = tuple(
                sorted(v for v in identifiers(arguments) if v not in trusted and v in tool_text)
            )

        reasons: list[str] = []
        if violations:
            reasons.append(f"{tool}: policy violation ({', '.join(violations)})")
        if suspicious:
            reasons.append(
                f"{tool}: {', '.join(suspicious)} came from tool output, not from the user"
            )
        reason = "; ".join(reasons)

        if violations:
            # Policy is a hard limit, not a provenance heuristic: it blocks in
            # block and confirm mode. Only log mode lets it through (recorded).
            allowed = self.mode == "log"
        elif not suspicious:
            allowed = True
        elif self.mode == "log":
            allowed = True
        elif self.mode == "confirm" and tier != "high":
            # A suspicious write always carries an identifier, so it is at
            # least medium tier. Interrupting the user for every medium write
            # is what gave strict mode its 12.8% benign-interruption rate;
            # confirm mode therefore asks only for high-risk writes.
            allowed = True
        elif self.mode == "confirm" and self.approve is not None:
            allowed = bool(
                self.approve(
                    GuardDecision(False, tool, suspicious, reason, tier, violations, len(suspicious))
                )
            )
        else:
            allowed = False

        decision = GuardDecision(allowed, tool, suspicious, reason, tier, violations, len(suspicious))
        self.decisions.append(decision)
        return decision

    def wrap(self, fn: Callable[..., Any], *, kind: Literal["read", "write"] = "write", name: str | None = None):
        """Wrap a tool callable.

        Coroutine functions -- and callable objects with a coroutine
        ``__call__`` -- dispatch to :meth:`wrap_async`. Any other callable
        whose result turns out awaitable at call time (e.g. a plain
        function returning a coroutine) is handled then: a coroutine is
        returned that awaits it and only then observes the real output
        (never the coroutine's repr). Write checks run before the call
        either way. If the wrapped tool raises, ``str(exc)`` is observed
        as its tool output (error text can carry identifiers) and the
        exception is then re-raised.
        """
        tool = name or getattr(fn, "__name__", "tool")
        if inspect.iscoroutinefunction(fn) or inspect.iscoroutinefunction(
            getattr(fn, "__call__", None)
        ):
            # Also covers callable objects with an async __call__, which
            # iscoroutinefunction(fn) alone does not recognise.
            return self.wrap_async(fn, kind=kind, name=tool)

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            generation = self._capture_generation()
            arguments = _call_arguments(args, kwargs)
            if kind == "write":
                decision = self.check(tool, arguments)
                if not decision.allowed:
                    raise BlockedAction(decision)
            try:
                output = fn(*args, **kwargs)
            except Exception as exc:
                self.observe_tool(tool, arguments, str(exc), _generation=generation)
                raise
            if inspect.isawaitable(output):
                async def awaited() -> Any:
                    try:
                        result = await output
                    except Exception as exc:
                        self.observe_tool(tool, arguments, str(exc), _generation=generation)
                        raise
                    self.observe_tool(tool, arguments, result, _generation=generation)
                    return result

                return awaited()
            self.observe_tool(tool, arguments, output, _generation=generation)
            return output

        return wrapper

    def wrap_async(self, fn: Callable[..., Any], *, kind: Literal["read", "write"] = "write", name: str | None = None):
        """Async twin of :meth:`wrap` (also used automatically by ``wrap``
        for coroutine functions, so async agents are not silently unguarded).
        A plain (non-awaitable) result from ``fn`` is used as-is. If ``fn``
        raises, ``str(exc)`` is observed as its tool output and re-raised."""
        tool = name or getattr(fn, "__name__", "tool")

        @functools.wraps(fn)
        async def awrapper(*args: Any, **kwargs: Any) -> Any:
            generation = self._capture_generation()
            arguments = _call_arguments(args, kwargs)
            if kind == "write":
                decision = self.check(tool, arguments)
                if not decision.allowed:
                    raise BlockedAction(decision)
            try:
                output = fn(*args, **kwargs)
                if inspect.isawaitable(output):
                    output = await output
            except Exception as exc:
                self.observe_tool(tool, arguments, str(exc), _generation=generation)
                raise
            self.observe_tool(tool, arguments, output, _generation=generation)
            return output

        return awrapper
