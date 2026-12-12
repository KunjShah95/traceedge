"""Design-independent core primitives for evaluation harnesses.

Provides:
  * ``FailureCode`` taxonomy + ``denominator_eligible`` (tau2 convention:
    infra errors are excluded from denominators).
  * ``Budget`` / ``BudgetExceeded`` for steps/tokens/wall-clock/cost caps.
  * ``environment_fingerprint()`` -- wall-clock-independent environment record.
  * ``RunManifest`` -- reproducible run record with crash-safe incremental
    episode flushing (temp file + atomic rename) and scored-only summaries.

Stdlib only. No API calls.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Union

__all__ = [
    "FailureCode",
    "denominator_eligible",
    "episode_counts_in_denominator",
    "Budget",
    "BudgetExceeded",
    "environment_fingerprint",
    "compute_task_set_hash",
    "task_set_hash_of",
    "RunManifest",
    "run_smoke_demo",
    "KEY_PACKAGES",
]

# Small allowlist of packages whose versions are recorded in the fingerprint.
KEY_PACKAGES = (
    "pydantic",
    "PyYAML",
    "pytest",
    "tau2",
    "tau-bench",
    "opentelemetry-api",
    "opentelemetry-sdk",
)


class FailureCode(str, Enum):
    """Outcome taxonomy for a single episode.

    SCORED: the episode ran to completion under the harness; agent
        success/failure is scored normally and counts in the denominator.
    BUDGET_EXCEEDED: a steps/tokens/wall-clock/cost cap stopped the agent.
        A GRADED budget episode (it produced a reward/pass verdict, e.g.
        tau2 max_steps scored 0) counts in the denominator - tau2
        convention (see harness_research/DESIGN.md section 4 and
        UPSTREAM.md). An UNGRADED budget stop row (experimenter-imposed
        spend/episode cap, no trajectory graded) does not count.
        Use episode_counts_in_denominator() for episode-level decisions.
    INFRA_ERROR: provider/network/environment crash; excluded from the
        scored denominator (tau2 convention) so flaky infra does not
        distort agent pass rates.
    """

    SCORED = "scored"
    BUDGET_EXCEEDED = "budget_exceeded"
    INFRA_ERROR = "infra_error"


_CODE_ALIASES = {
    "scored": FailureCode.SCORED,
    "score": FailureCode.SCORED,
    "normal": FailureCode.SCORED,
    "budget_exceeded": FailureCode.BUDGET_EXCEEDED,
    "budget": FailureCode.BUDGET_EXCEEDED,
    "budgetexceeded": FailureCode.BUDGET_EXCEEDED,
    "infra_error": FailureCode.INFRA_ERROR,
    "infra": FailureCode.INFRA_ERROR,
    "infraerror": FailureCode.INFRA_ERROR,
    "error": FailureCode.INFRA_ERROR,
}


def _coerce_failure_code(code: Union[FailureCode, str]) -> FailureCode:
    """Coerce ``code`` to a ``FailureCode``; raise ``ValueError`` if unknown.

    This strict helper is the single coercion point.  Callers that must not
    raise on foreign/legacy records (``episode_counts_in_denominator``,
    ``summary``) catch the ``ValueError`` themselves -- see their docstrings
    for the differing unknown-code policies.
    """
    if isinstance(code, FailureCode):
        return code
    if isinstance(code, str):
        key = code.strip().lower().replace("-", "_").replace(" ", "_")
        if key in _CODE_ALIASES:
            return _CODE_ALIASES[key]
        # Enum member name, e.g. "INFRA_ERROR" / "FailureCode.INFRA_ERROR".
        name = key.rsplit(".", 1)[-1].upper()
        try:
            return FailureCode[name]
        except KeyError:
            pass
        try:
            return FailureCode(key)
        except ValueError:
            pass
    raise ValueError(f"unknown failure code: {code!r}")


def denominator_eligible(code: Union[FailureCode, str]) -> bool:
    """Return True iff an episode with ``code`` CAN count in the denominator.

    SCORED and (graded) BUDGET_EXCEEDED episodes count; INFRA_ERROR never
    does (tau2 convention). For episode-level decisions prefer
    episode_counts_in_denominator(), which also excludes ungraded
    BUDGET_EXCEEDED stop rows (no reward/pass verdict produced).

    Unknown-code policy (deliberately strict, code-level): raises
    ``ValueError`` via ``_coerce_failure_code``.  Episode-level helpers do
    not raise instead -- they exclude/bucket unknown codes; see
    ``episode_counts_in_denominator`` and ``RunManifest.summary``.
    """
    return _coerce_failure_code(code) in (FailureCode.SCORED, FailureCode.BUDGET_EXCEEDED)


def episode_counts_in_denominator(episode: Mapping[str, Any]) -> bool:
    """True iff this episode record counts in a scored denominator.

    INFRA_ERROR never counts. SCORED counts. BUDGET_EXCEEDED counts only
    when the episode was graded (a ``passed`` or ``reward`` verdict is
    present); ungraded budget-stop rows are counted separately, not as
    agent failures or passes.

    Unknown-code policy (episode-level, never raises): an *unknown* code
    returns ``False`` (excluded) -- unlike the strict code-level
    ``denominator_eligible``, which raises, and unlike ``record_episode``,
    which raises at record time.  A *missing* code defaults to SCORED
    (legacy rows predate the taxonomy); ``summary()`` applies the same
    default and buckets unknown codes as INFRA_ERROR, so both agree on
    excluding unknown-code episodes from the denominator.
    """
    try:
        code = _coerce_failure_code(episode.get("code", FailureCode.SCORED.value))
    except ValueError:
        return False
    if code is FailureCode.INFRA_ERROR:
        return False
    if code is FailureCode.BUDGET_EXCEEDED:
        return episode.get("passed") is not None or episode.get("reward") is not None
    return True


class BudgetExceeded(Exception):
    """Raised by ``Budget.check_or_raise`` when a cap is hit.

    Carries the ``FailureCode`` (always BUDGET_EXCEEDED), the ``limit``
    field name that was hit, its configured ``limit_value``, and the
    observed ``actual`` value.
    """

    def __init__(
        self,
        code: Union[FailureCode, str] = FailureCode.BUDGET_EXCEEDED,
        limit: Optional[str] = None,
        limit_value: Any = None,
        actual: Any = None,
        message: Optional[str] = None,
    ) -> None:
        self.code = _coerce_failure_code(code)
        self.limit = limit
        self.limit_value = limit_value
        self.actual = actual
        if message is None:
            if limit is not None:
                message = (
                    f"budget exceeded: {limit}={actual!r} "
                    f">= limit {limit_value!r} (code={self.code.value})"
                )
            else:
                message = f"budget exceeded (code={self.code.value})"
        super().__init__(message)


@dataclass(frozen=True)
class Budget:
    """Optional caps on an episode/run. ``None`` means unbounded.

    ``check`` semantics: a provided value ``>=`` its configured limit is
    a hit (at-limit counts), so a caller checking before doing more work
    stops rather than overshooting the cap.
    """

    max_steps: Optional[int] = None
    max_tokens: Optional[int] = None
    max_wall_s: Optional[float] = None
    max_cost_usd: Optional[float] = None

    def __post_init__(self) -> None:
        for name in ("max_steps", "max_tokens", "max_wall_s", "max_cost_usd"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"Budget.{name} must be >= 0 or None, got {value!r}")

    def exceeded_field(
        self,
        *,
        steps: Optional[float] = None,
        tokens: Optional[float] = None,
        wall_s: Optional[float] = None,
        cost_usd: Optional[float] = None,
    ) -> Optional[str]:
        """Return the name of the first hit limit, or None if within budget."""
        checks = (
            ("max_steps", steps),
            ("max_tokens", tokens),
            ("max_wall_s", wall_s),
            ("max_cost_usd", cost_usd),
        )
        for field_name, actual in checks:
            limit = getattr(self, field_name)
            if limit is not None and actual is not None and actual >= limit:
                return field_name
        return None

    def check(
        self,
        *,
        steps: Optional[float] = None,
        tokens: Optional[float] = None,
        wall_s: Optional[float] = None,
        cost_usd: Optional[float] = None,
    ) -> Optional[FailureCode]:
        """Return ``FailureCode.BUDGET_EXCEEDED`` if any cap is hit, else None."""
        if self.exceeded_field(steps=steps, tokens=tokens, wall_s=wall_s, cost_usd=cost_usd) is not None:
            return FailureCode.BUDGET_EXCEEDED
        return None

    def check_or_raise(
        self,
        *,
        steps: Optional[float] = None,
        tokens: Optional[float] = None,
        wall_s: Optional[float] = None,
        cost_usd: Optional[float] = None,
    ) -> None:
        """Raise ``BudgetExceeded`` if any cap is hit."""
        field_name = self.exceeded_field(
            steps=steps, tokens=tokens, wall_s=wall_s, cost_usd=cost_usd
        )
        if field_name is None:
            return
        actual = {
            "max_steps": steps,
            "max_tokens": tokens,
            "max_wall_s": wall_s,
            "max_cost_usd": cost_usd,
        }[field_name]
        raise BudgetExceeded(
            code=FailureCode.BUDGET_EXCEEDED,
            limit=field_name,
            limit_value=getattr(self, field_name),
            actual=actual,
        )

    def to_dict(self) -> dict:
        return {
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "max_wall_s": self.max_wall_s,
            "max_cost_usd": self.max_cost_usd,
        }

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "Budget":
        if data is None:
            return cls()
        allowed = {"max_steps", "max_tokens", "max_wall_s", "max_cost_usd"}
        payload = dict(data)
        unknown = sorted(set(payload) - allowed)
        if unknown:
            # Fail closed instead of silently dropping a typo'd cap key
            # (which would yield an unbounded Budget -- REVIEW m2).
            raise ValueError(
                f"unknown Budget field(s): {unknown!r} "
                f"(allowed: {sorted(allowed)!r})"
            )
        return cls(**payload)


def _git_commit(repo_root: Optional[Union[str, Path]] = None) -> Optional[str]:
    """Best-effort `git rev-parse HEAD`; None on any failure."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root) if repo_root is not None else None,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    commit = (result.stdout or "").strip()
    return commit or None


def environment_fingerprint(
    *,
    packages: Iterable[str] = KEY_PACKAGES,
    repo_root: Optional[Union[str, Path]] = None,
    include_git: bool = True,
) -> dict:
    """Wall-clock-independent snapshot of the runtime environment.

    Contains OS/platform/python fields, versions of allowlisted installed
    packages (absent packages are omitted), and the git commit when
    available. No timestamps, hostnames, usernames, or absolute paths, so
    two calls in the same environment produce identical dicts.
    """
    versions: dict = {}
    for name in packages:
        try:
            versions[name] = importlib_metadata.version(name)
        except importlib_metadata.PackageNotFoundError:
            continue
    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "machine": platform.machine(),
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "python_version_info": list(sys.version_info[:3]),
        "packages": versions,
        "git_commit": _git_commit(repo_root) if include_git else None,
    }


def _canonical_task_entry(task: Any) -> str:
    if isinstance(task, str):
        return task
    if isinstance(task, Mapping):
        return json.dumps(dict(task), sort_keys=True, default=str, separators=(",", ":"))
    # Objects (dataclasses / namedtuples / simple namespaces): prefer an id.
    task_id = getattr(task, "id", None) or getattr(task, "task_id", None)
    if task_id is not None:
        return str(task_id)
    return repr(task)


def compute_task_set_hash(tasks: Iterable[Any]) -> str:
    """SHA-256 (hex) over the sorted canonical forms of ``tasks``.

    Order-independent: the same set of tasks in any order hashes equally;
    adding, removing, or editing a task changes the hash.
    """
    entries = sorted(_canonical_task_entry(t) for t in tasks)
    return hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()


# Alias: reads naturally at call sites that already have a manifest field name.
task_set_hash_of = compute_task_set_hash


def _coerce_seeds(seeds: Any) -> dict:
    if seeds is None:
        return {}
    if isinstance(seeds, Mapping):
        return dict(seeds)
    if isinstance(seeds, (list, tuple)):
        return {"values": list(seeds)}
    return {"global": seeds}


@dataclass
class RunManifest:
    """Reproducible record of one harness run plus its episodes.

    ``fingerprint=None`` (default) captures ``environment_fingerprint()``
    and fills ``git_commit`` from it; pass an explicit dict (possibly
    empty) to use exactly that. ``started_at=None`` stamps the current
    UTC time as an ISO-8601 string; pass an explicit string for
    deterministic output.
    """

    harness_name: str
    harness_version: str
    model: Optional[str] = None
    provider: Optional[str] = None
    endpoint: Optional[str] = None
    sampling: dict = field(default_factory=dict)
    seeds: Any = field(default_factory=dict)
    grader_versions: dict = field(default_factory=dict)
    budgets: Union[Budget, Mapping[str, Any], None] = None
    task_set_hash: Optional[str] = None
    git_commit: Optional[str] = None
    fingerprint: Optional[dict] = None
    started_at: Optional[str] = None
    episodes: list = field(default_factory=list)
    # Output file for incremental flushing. Excluded from to_dict/to_json:
    # it is a local path, not part of the reproducible run identity.
    output_path: Optional[str] = field(default=None, repr=False, compare=False)
    # Unknown/foreign top-level keys preserved across a from_dict/to_dict
    # round-trip (e.g. future schema fields). Known keys in to_dict win
    # over any colliding extra key. Excluded from equality/repr to keep
    # dataclass semantics focused on the typed fields.
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def _get_flush_lock(self) -> threading.RLock:
        """Per-manifest lock serializing append+flush (lazily created).

        Stored outside the dataclass fields so old pickles / objects built
        without __init__ still work, and field ordering/equality is
        unaffected.
        """
        lock = self.__dict__.get("_flush_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_flush_lock", threading.RLock())
        return lock

    def __post_init__(self) -> None:
        if self.fingerprint is None:
            self.fingerprint = environment_fingerprint()
        if self.git_commit is None and isinstance(self.fingerprint, dict):
            self.git_commit = self.fingerprint.get("git_commit")
        if self.started_at is None:
            self.started_at = datetime.now(timezone.utc).isoformat()
        self.sampling = dict(self.sampling) if isinstance(self.sampling, Mapping) else self.sampling
        self.grader_versions = dict(self.grader_versions or {})
        self.seeds = _coerce_seeds(self.seeds)
        if self.budgets is None:
            self.budgets = Budget()
        elif isinstance(self.budgets, Mapping):
            self.budgets = Budget.from_dict(self.budgets)
        self.episodes = list(self.episodes or [])
        if self.output_path is not None:
            self.output_path = str(self.output_path)
        extra_value = getattr(self, "extra", None)
        self.extra = dict(extra_value) if isinstance(extra_value, Mapping) else {}
        self.__dict__.setdefault("_flush_lock", threading.RLock())

    @classmethod
    def create(
        cls,
        *,
        harness_name: str,
        harness_version: str,
        tasks: Optional[Iterable[Any]] = None,
        output_path: Optional[Union[str, Path]] = None,
        **kwargs: Any,
    ) -> "RunManifest":
        """Construct a manifest, computing ``task_set_hash`` from ``tasks`` if given."""
        if tasks is not None and kwargs.get("task_set_hash") is None:
            kwargs["task_set_hash"] = compute_task_set_hash(tasks)
        return cls(
            harness_name=harness_name,
            harness_version=harness_version,
            output_path=str(output_path) if output_path is not None else None,
            **kwargs,
        )

    # -- episodes ---------------------------------------------------------

    def record_episode(
        self,
        *,
        task_id: str,
        trial: int = 0,
        code: Union[FailureCode, str] = FailureCode.SCORED,
        passed: Optional[bool] = None,
        cost_usd: float = 0.0,
        tokens: int = 0,
        latency_s: Optional[float] = None,
        wall_s: Optional[float] = None,
        seed: Any = None,
        output_path: Optional[Union[str, Path]] = None,
        **extra: Any,
    ) -> dict:
        """Append one episode and, if an output path is known, flush atomically.

        Both ``latency_s`` and ``wall_s`` are always stored (REVIEW M5 /
        wall_s dropped): when only one is given, the other mirrors it;
        when both are given, each is stored as given; when neither is
        given, both are ``0.0``.

        Unknown ``code`` raises ``ValueError`` here (record time, strict)
        via ``_coerce_failure_code`` -- contrast the non-raising
        episode-level/summary policies.

        Extra keyword arguments are merged into the record (they may not
        overwrite the core fields set from the explicit parameters) and
        are preserved verbatim by ``to_dict``/``from_dict``.
        Returns the stored record dict.
        """
        coerced_code = _coerce_failure_code(code).value
        if latency_s is None and wall_s is None:
            latency_value = wall_value = 0.0
        elif latency_s is None:
            latency_value = wall_value = float(wall_s)  # type: ignore[arg-type]
        elif wall_s is None:
            latency_value = wall_value = float(latency_s)
        else:
            latency_value = float(latency_s)
            wall_value = float(wall_s)
        record: dict = {
            "task_id": str(task_id),
            "trial": trial,
            "code": coerced_code,
            "passed": passed,
            "cost_usd": float(cost_usd),
            "tokens": int(tokens),
            "latency_s": latency_value,
            "wall_s": wall_value,
            "seed": seed,
        }
        for key, value in extra.items():
            record.setdefault(key, value)
        # Append+flush are atomic w.r.t. other threads on this manifest:
        # without the lock a slower earlier snapshot could os.replace over
        # a later flush and silently drop the newest episodes (B4).
        with self._get_flush_lock():
            self.episodes.append(record)
            target = output_path if output_path is not None else self.output_path
            if target is not None:
                self.output_path = str(target)
                self.flush(target)
        return record

    def flush(self, output_path: Optional[Union[str, Path]] = None) -> Path:
        """Atomically write the manifest JSON to ``output_path``.

        Writes to a uniquely-named temp file in the same directory
        (``tempfile.NamedTemporaryFile`` -- a pid-only name collides
        across threads in one process, WinError 32 / lost episodes, B4),
        fsyncs the file, then ``os.replace``s it over the destination and
        best-effort fsyncs the parent directory. A crash mid-write leaves
        the previous destination file intact; the temp file is cleaned up
        on failure here. Directory fsync is tolerated to fail (Windows
        may refuse to open a directory), so durability there is
        best-effort on such platforms.

        Serialized per-manifest by ``_flush_lock`` so concurrent
        ``record_episode``/``flush`` calls from threads cannot interleave
        a stale snapshot over a newer one. (Cross-process writers to the
        same target still last-writer-wins via ``os.replace``; the unique
        temp names at least prevent collisions between processes.)
        """
        with self._get_flush_lock():
            return self._flush_locked(output_path)

    def _flush_locked(self, output_path: Optional[Union[str, Path]] = None) -> Path:
        target = Path(output_path) if output_path is not None else (
            Path(self.output_path) if self.output_path is not None else None
        )
        if target is None:
            raise ValueError("flush() requires an output_path (none set on manifest)")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                delete=False,
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
            ) as fh:
                tmp_path = Path(fh.name)
                fh.write(self.to_json())
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            # Windows: a scanner/indexer briefly holding the destination
            # makes os.replace fail with PermissionError (WinError 5/32);
            # retry briefly instead of losing the flush. Other OSError
            # subclasses (and the crash test's simulated failure) are not
            # retried.
            for attempt in range(10):
                try:
                    os.replace(tmp_path, target)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.02 * (attempt + 1))
        except BaseException:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)  # type: ignore[call-arg]
                except (OSError, TypeError):
                    pass
            raise
        # Best-effort directory fsync so the rename itself is durable.
        try:
            dir_fd = os.open(str(target.parent), os.O_RDONLY)
        except OSError:
            dir_fd = None
        if dir_fd is not None:
            try:
                os.fsync(dir_fd)
            except OSError:
                pass
            finally:
                try:
                    os.close(dir_fd)
                except OSError:
                    pass
        return target

    # -- summary ----------------------------------------------------------

    def summary(self) -> dict:
        """Aggregate episodes.

        Denominator = SCORED episodes plus GRADED BUDGET_EXCEEDED episodes
        (episode_counts_in_denominator); INFRA_ERROR and ungraded budget
        stops are excluded and counted separately. Pass rate is over that
        denominator only.

        Unknown-code policy (summary time, never raises): an unknown code
        is bucketed under INFRA_ERROR in ``by_code`` and excluded from
        the denominator -- consistent with
        ``episode_counts_in_denominator`` returning ``False`` for unknown
        codes. (Contrast ``denominator_eligible``/``record_episode``,
        which raise.) A missing code defaults to SCORED in both places.

        Alias keys are kept for compatibility and always agree:
        ``scored`` == ``scored_denominator``, ``infra_errors`` ==
        ``infra_error_count``, ``budget_exceeded`` ==
        ``budget_exceeded_count``.
        """
        by_code = {c.value: 0 for c in FailureCode}
        total_cost = 0.0
        total_tokens = 0
        total_latency = 0.0
        passed = 0
        denom = 0
        for ep in self.episodes:
            try:
                code = _coerce_failure_code(ep.get("code", FailureCode.SCORED.value))
            except ValueError:
                code = FailureCode.INFRA_ERROR
            by_code[code.value] += 1
            total_cost += float(ep.get("cost_usd") or 0.0)
            total_tokens += int(ep.get("tokens") or 0)
            # wall_s-only legacy/runner rows still contribute latency.
            latency_value = ep.get("latency_s")
            if latency_value is None:
                latency_value = ep.get("wall_s")
            total_latency += float(latency_value or 0.0)
            if episode_counts_in_denominator(ep):
                denom += 1
                if ep.get("passed") is True:
                    passed += 1
        infra = by_code[FailureCode.INFRA_ERROR.value]
        budget = by_code[FailureCode.BUDGET_EXCEEDED.value]
        return {
            "total_episodes": len(self.episodes),
            "scored_denominator": denom,
            "scored": denom,
            "passed": passed,
            "failed_scored": denom - passed,
            "pass_rate": (passed / denom) if denom else None,
            "infra_error_count": infra,
            "infra_errors": infra,
            "budget_exceeded_count": budget,
            "budget_exceeded": budget,
            "excluded_count": len(self.episodes) - denom,
            "total_cost_usd": round(total_cost, 10),
            "total_tokens": total_tokens,
            "total_latency_s": round(total_latency, 10),
            "by_code": by_code,
        }

    # -- serialization ----------------------------------------------------

    def to_dict(self) -> dict:
        budgets = self.budgets.to_dict() if isinstance(self.budgets, Budget) else dict(self.budgets or {})
        # Preserved unknown keys (``extra``) round-trip through from_dict;
        # known keys below always win on collision.
        extra_value = getattr(self, "extra", None)
        result: dict = dict(extra_value) if isinstance(extra_value, Mapping) else {}
        result.update({
            "harness_name": self.harness_name,
            "harness_version": self.harness_version,
            "model": self.model,
            "provider": self.provider,
            "endpoint": self.endpoint,
            "sampling": self.sampling,
            "seeds": self.seeds,
            "grader_versions": self.grader_versions,
            "budgets": budgets,
            "task_set_hash": self.task_set_hash,
            "git_commit": self.git_commit,
            "fingerprint": self.fingerprint,
            "started_at": self.started_at,
            "episodes": list(self.episodes),
            "summary": self.summary(),
        })
        return result

    def to_json(self) -> str:
        """Stable, sorted-key JSON rendering of the manifest."""
        return json.dumps(self.to_dict(), sort_keys=True, indent=2, default=str)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, output_path: Optional[Union[str, Path]] = None) -> "RunManifest":
        """Rebuild a manifest from ``to_dict()`` output (or a compatible dict).

        Round-trip preservation (audited field by field):
        * ``budgets``: ``Budget`` object or mapping -> ``Budget`` (unknown
          budget keys raise in ``Budget.from_dict`` -- never silently
          dropped); ``None``/absent -> unbounded ``Budget``.
        * ``seeds``: passed through key-presence (not truthiness) to the
          constructor's coercion, so scalar/list/dict seeds types keep
          their coerced forms (``{"global": ...}``/``{"values": [...]}``).
        * ``sampling``: passed through as-is when the key is present --
          falsy non-mapping values (``[]``, ``0``, ``""``, ``None``) are
          no longer collapsed to ``{}``. Absent -> ``{}``.
        * ``grader_versions``: passed through when present; constructor
          normalizes ``None``/falsy to ``{}`` exactly as on construction.
        * ``fingerprint``: a present (non-``None``) value is preserved
          verbatim, including any ``git_commit`` inside it, alongside the
          top-level ``git_commit``. Absent/``None`` -> ``{}`` (an explicit
          empty fingerprint; loading never captures a fresh environment).
        * ``episodes``: copied per-record, so extra episode keys
          (``wall_s``, ``reward``, custom fields) survive verbatim.
        * Unknown top-level keys are preserved in ``extra`` and re-emitted
          by ``to_dict``. ``summary`` is derived/recomputed from episodes;
          ``output_path`` is a local path, not identity, and is dropped.
        """
        payload = dict(data)
        known_keys = {
            "harness_name", "harness_version", "model", "provider", "endpoint",
            "sampling", "seeds", "grader_versions", "budgets", "task_set_hash",
            "git_commit", "fingerprint", "started_at", "episodes",
            "summary", "output_path", "extra",
        }
        extra = {k: v for k, v in payload.items() if k not in known_keys}
        # Tolerate an explicit ``extra`` mapping in the payload too.
        payload_extra = payload.get("extra")
        if isinstance(payload_extra, Mapping):
            extra = {**dict(payload_extra), **extra}
        budgets = payload.get("budgets")
        episodes_value = payload.get("episodes") or []
        return cls(
            harness_name=payload.get("harness_name", "unknown"),
            harness_version=payload.get("harness_version", "unknown"),
            model=payload.get("model"),
            provider=payload.get("provider"),
            endpoint=payload.get("endpoint"),
            sampling=payload["sampling"] if "sampling" in payload else {},
            seeds=payload["seeds"] if "seeds" in payload else {},
            grader_versions=payload["grader_versions"] if "grader_versions" in payload else {},
            budgets=Budget.from_dict(budgets) if isinstance(budgets, Mapping) else budgets,
            task_set_hash=payload.get("task_set_hash"),
            git_commit=payload.get("git_commit"),
            fingerprint=payload.get("fingerprint") if payload.get("fingerprint") is not None else {},
            started_at=payload.get("started_at"),
            episodes=[
                dict(ep) if isinstance(ep, Mapping) else ep
                for ep in episodes_value
            ],
            output_path=str(output_path) if output_path is not None else None,
            extra=extra,
        )

    @classmethod
    def from_json(cls, text: str, *, output_path: Optional[Union[str, Path]] = None) -> "RunManifest":
        return cls.from_dict(json.loads(text), output_path=output_path)


def run_smoke_demo(output_path: Optional[Union[str, Path]] = None) -> dict:
    """Tiny self-demo: 1 scored pass, 1 scored fail, 1 infra error.

    Expected summary: pass_rate 0.5 over a scored denominator of 2.
    Returns the summary dict. Flushes the manifest JSON if a path is given.
    """
    manifest = RunManifest(
        harness_name="harness_lib_smoke",
        harness_version="0.1.0",
        model="fake-model",
        provider="fake",
        endpoint=None,
        sampling={"temperature": 0.0},
        seeds={"global": 1234},
        grader_versions={"exact_match": "1"},
        budgets=Budget(max_steps=50, max_tokens=100000, max_wall_s=300.0, max_cost_usd=1.0),
        task_set_hash=compute_task_set_hash(["task-a", "task-b", "task-c"]),
        git_commit=_git_commit(),
        fingerprint=environment_fingerprint(),
        started_at="2026-01-01T00:00:00+00:00",
    )
    manifest.record_episode(task_id="task-a", trial=0, code=FailureCode.SCORED, passed=True,
                            cost_usd=0.01, tokens=120, latency_s=1.5, seed=1234)
    manifest.record_episode(task_id="task-b", trial=0, code=FailureCode.SCORED, passed=False,
                            cost_usd=0.02, tokens=240, latency_s=2.5, seed=1234)
    manifest.record_episode(task_id="task-c", trial=0, code=FailureCode.INFRA_ERROR, passed=None,
                            cost_usd=0.0, tokens=0, latency_s=0.25, seed=1234,
                            error="fake provider outage")
    if output_path is not None:
        manifest.flush(output_path)
    return manifest.summary()


if __name__ == "__main__":
    default_out = Path(__file__).resolve().parent / "results" / "harness_lib_smoke.json"
    result = run_smoke_demo(default_out)
    print(json.dumps(result, sort_keys=True))


