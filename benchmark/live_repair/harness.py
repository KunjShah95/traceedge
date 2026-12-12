"""Shared harness-identity helpers for the live-repair pilot (Wave-2).

Stdlib-only apart from ``benchmark.harness_lib`` -- deliberately no tau2
imports here, so every helper is unit-testable without a tau2 checkout
or any API key. Adopted primitives (per AUDIT_OURS.md top-10 #1): the
``FailureCode``/``Budget`` taxonomy, decided via ``harness_lib`` rather
than re-invented string matching in the runner/pilot.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping, Optional

from benchmark.harness_lib import Budget, FailureCode, denominator_eligible, episode_counts_in_denominator

__all__ = [
    "ORACLE_GOLD_DERIVED",
    "derived_seed",
    "canonical_json",
    "sampling_hash",
    "compute_config_hash",
    "resume_key",
    "episode_resume_key",
    "episode_code",
    "is_episode_done",
    "partition_resume",
    "classify_endpoint",
    "endpoint_info",
    "provider_pin_attempt_info",
    "build_llm_args",
    "extract_served_metadata",
    "verify_provider_pin",
    "code_for_termination",
    "budget_dict_for_episode",
    "sha256_file",
    "atomic_write_json",
]

#: Every verdict in this harness is derived from gold actions replayed on
#: a fresh env (see gold_contracts.py); stamp it on every episode record.
ORACLE_GOLD_DERIVED = "gold-derived"

# OpenRouter provider slugs are the lowercase vendor names. For the
# pilot's known-good model (openai/gpt-4o-mini) the serving provider is
# OpenAI; pinning order+only to it makes the routed endpoint part of the
# recorded config instead of a silent per-request routing choice.
# Only OpenRouter-routed forms: a direct-provider model has no routing
# to pin (and must not receive an OpenRouter ``extra_body``).
_KNOWN_PROVIDER_BY_MODEL = {
    "openrouter/openai/gpt-4o-mini": "openai",
}


# --- derived seeds -------------------------------------------------------

def derived_seed(base_seed: int, task_id: str, arm: str, trial: int = 0) -> int:
    """Per-episode seed in signed-32-bit-safe range:
    ``(base + int(sha256(f"{task_id}|{arm}|{trial}")[:8], 16)) % 2**31``.

    The same (task, arm, trial) always derives the same seed from a base
    seed; different tasks/arms/trials derive different seeds, so task
    streams are decorrelated (AUDIT_OURS top-10 #8). The modulo keeps the
    result inside the seed range accepted by common providers/APIs
    (unbounded values up to ~2**32 overflow signed-32-bit seed fields).
    """
    digest = hashlib.sha256(f"{task_id}|{arm}|{trial}".encode("utf-8")).hexdigest()
    return (int(base_seed) + int(digest[:8], 16)) % (2**31)


# --- config / resume identity --------------------------------------------

def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str, separators=(",", ":"))


def sampling_hash(llm_args_agent: Mapping[str, Any],
                  llm_args_user: Optional[Mapping[str, Any]] = None) -> str:
    payload = {"agent": dict(llm_args_agent),
               "user": dict(llm_args_user) if llm_args_user is not None else dict(llm_args_agent)}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def compute_config_hash(*, model: str, base_seed: int, sampling_hash_value: str,
                        task_set_hash: Optional[str], extra: Optional[Mapping[str, Any]] = None) -> str:
    """Hash of the resume-identity config (everything except task/arm/trial).

    Resume key is ``(task_id, arm, model, seed, sampling_hash,
    task_set_hash)``; this hash covers the config half (model, base
    seed, sampling, task set), so two episodes are comparable iff their
    config hashes match. The provider pin rides inside ``llm_args`` and
    is therefore covered via ``sampling_hash``; an OpenRouter->direct
    fallback changes the model string and hence the hash.

    ``extra`` is an optional caller-supplied mapping folded into the
    hash when present (the pilot passes grader/tau2 provenance, budgets,
    episode timeout and max repair steps there, so a tau2/grader upgrade
    or a budget change cannot silently reuse stale verdicts). Callers
    that omit ``extra`` get exactly the Wave-2 four-field payload.
    """
    payload: dict[str, Any] = {
        "model": model,
        "seed": int(base_seed),
        "sampling_hash": sampling_hash_value,
        "task_set_hash": task_set_hash,
    }
    if extra:
        payload["extra"] = dict(extra)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def resume_key(task_id: str, arm: str, model: str, base_seed: int,
               sampling_hash_value: str, task_set_hash: Optional[str],
               trial: int = 0, derived_seed_value: Optional[int] = None) -> tuple:
    return (str(task_id), arm, model, int(base_seed), sampling_hash_value,
            task_set_hash, int(trial), derived_seed_value)


def episode_resume_key(episode: Mapping[str, Any]) -> tuple:
    """Per-episode done-ness key: ``(task_id, arm, trial, derived_seed)``.

    Trial defaults to 0 and the seed to None for legacy records, so old
    rows still key deterministically (they are kept only when no
    ``base_seed`` verification is requested -- see ``partition_resume``).
    """
    trial = episode.get("trial", 0)
    trial = 0 if trial is None else int(trial)
    derived = episode.get("derived_seed")
    if derived is None:
        derived = episode.get("seed")
    return (str(episode.get("task_id")), episode.get("arm"), trial, derived)


def episode_code(episode: Mapping[str, Any]) -> FailureCode:
    """Failure code of a stored episode, tolerant of legacy records."""
    code = episode.get("code")
    if code:
        try:
            return FailureCode(str(code).rsplit(".", 1)[-1].lower())
        except ValueError:
            return FailureCode.INFRA_ERROR
    if episode.get("error"):
        return FailureCode.INFRA_ERROR
    return FailureCode.SCORED


def _seed_identity_ok(episode: Mapping[str, Any], base_seed: Optional[int]) -> bool:
    """True iff the episode's stamped derived seed matches the derivation
    from ``base_seed`` for its (task_id, arm, trial). When ``base_seed``
    is None the check is skipped (legacy callers); when a base seed is
    given, a record carrying a different ``base_seed`` stamp, a wrong
    ``derived_seed``/``seed``, or no seed at all cannot be verified."""
    if base_seed is None:
        return True
    stamped_base = episode.get("base_seed")
    if stamped_base is not None and int(stamped_base) != int(base_seed):
        return False
    _task, _arm, trial, derived = episode_resume_key(episode)
    if derived is None:
        return False
    return int(derived) == derived_seed(int(base_seed), str(episode.get("task_id")),
                                         episode.get("arm"), trial)


def is_episode_done(episode: Mapping[str, Any], current_config_hash: Optional[str],
                    *, base_seed: Optional[int] = None) -> bool:
    """True iff ``episode`` may be skipped on resume.

    Requires an exact config-hash match (legacy records without one
    never match), no error, denominator eligibility at the episode
    level (scored and GRADED budget episodes are done; error/infra and
    ungraded budget-stop rows are retriable, never "done"), and -- when
    ``base_seed`` is given -- a derived seed that matches the current
    derivation for its (task_id, arm, trial).
    """
    if current_config_hash is None or episode.get("config_hash") != current_config_hash:
        return False
    if episode.get("error"):
        return False
    if not _seed_identity_ok(episode, base_seed):
        return False
    return episode_counts_in_denominator(episode)


def partition_resume(episodes: list[dict], current_config_hash: Optional[str],
                     *, base_seed: Optional[int] = None):
    """Split prior episodes for a resumed run.

    Returns ``(kept, done_keys, mismatch, retriable)`` where ``kept`` are
    the episodes carried into the resumed run (matching config and seed
    identity, scored, no error), ``done_keys`` their per-episode resume
    keys ``(task_id, arm, trial, derived_seed)`` (see
    ``episode_resume_key``), ``mismatch`` the dropped episodes whose
    config hash differs (or is absent -- legacy) or whose trial/seed
    identity does not verify against ``base_seed``, and ``retriable``
    the dropped matching episodes that errored / were infra or budget
    rows. Duplicate done episodes for the same key are deduplicated
    keeping the last; superseded duplicates land in ``mismatch`` so the
    caller can archive/report them instead of double-counting
    denominators. Mismatched episodes are *dropped* from the resumed
    run (the caller archives them), never silently mixed in.
    """
    kept_by_key: dict[tuple, dict] = {}
    mismatch, retriable = [], []
    for ep in episodes or []:
        if ep.get("config_hash") != current_config_hash:
            mismatch.append(ep)
        elif base_seed is not None and not _seed_identity_ok(ep, base_seed):
            mismatch.append(ep)
        elif is_episode_done(ep, current_config_hash, base_seed=base_seed):
            key = episode_resume_key(ep)
            if key in kept_by_key:
                mismatch.append(kept_by_key[key])
            kept_by_key[key] = ep
        else:
            retriable.append(ep)
    return list(kept_by_key.values()), set(kept_by_key), mismatch, retriable


# --- provider pinning / endpoint classification ---------------------------

def classify_endpoint(model: str) -> str:
    """Machine-readable endpoint class for a (resolved) model string.

    Case-insensitive (``OpenRouter/...`` and ``OPENROUTER/...`` classify
    as openrouter), so a case variant cannot silently escape pinning.
    """
    low = str(model or "").lower()
    if low.startswith("openrouter/"):
        return "openrouter"
    if low.startswith("openai/") or low in ("gpt-4o-mini",) or low.startswith("gpt-"):
        return "openai_direct"
    return "other"


def provider_pin_for_model(model: str) -> Optional[dict]:
    """OpenRouter routing pin for ``model``, or None if no pin applies.

    Known-good mapping first (gpt-4o-mini -> openai); otherwise, for an
    ``openrouter/<vendor>/<model>`` string, the vendor segment is used
    as the sole allowed provider. An openrouter model *without* a
    vendor segment (``openrouter/gpt-4o-mini``, ``openrouter//x``)
    yields None -- there is no vendor to pin; callers must stamp the
    skip reason (see ``provider_pin_attempt_info``) instead of silently
    dropping an empty pin. Matching is case-insensitive. Returns a
    fresh dict each call.
    """
    if not model:
        return None
    low = str(model).lower()
    if low in _KNOWN_PROVIDER_BY_MODEL:
        slug = _KNOWN_PROVIDER_BY_MODEL[low]
    elif low.startswith("openrouter/"):
        parts = low.split("/")
        if len(parts) < 3 or not parts[1].strip():
            return None
        slug = parts[1].strip()
    else:
        return None
    return {"order": [slug], "only": [slug], "allow_fallbacks": False}


def provider_pin_attempt_info(model: str, *, pin_enabled: bool = True) -> dict:
    """Pin outcome for ``model``: ``{provider_pin, pin_skipped_reason, pin_attempted}``.

    ``provider_pin`` is None whenever no pin is sent; the reason then
    says why (pinning disabled, not an openrouter model, or an
    openrouter model with no vendor segment to pin). ``pin_attempted``
    is True only when an actual pin dict will be sent.
    """
    pin = provider_pin_for_model(model) if pin_enabled else None
    if pin is not None:
        reason = None
    elif not pin_enabled:
        reason = "pinning disabled (pin_provider=False)"
    elif classify_endpoint(model) == "openrouter":
        reason = ("openrouter model without a vendor segment "
                  "(expected openrouter/<vendor>/<model>); provider pin skipped")
    else:
        reason = "not an openrouter model; no OpenRouter routing to pin"
    return {"provider_pin": pin, "pin_skipped_reason": reason,
            "pin_attempted": pin is not None}


def endpoint_info(requested_model: str, resolved_model: str) -> dict:
    """Endpoint stamp for meta/records, incl. OpenRouter->direct fallback."""
    req_class, res_class = classify_endpoint(requested_model), classify_endpoint(resolved_model)
    attempt = provider_pin_attempt_info(resolved_model)
    return {
        "endpoint_class": res_class,
        "requested_endpoint_class": req_class,
        "requested_model": requested_model,
        "resolved_model": resolved_model,
        "fallback_from_openrouter": req_class == "openrouter" and res_class != "openrouter",
        "provider_pin": attempt["provider_pin"],
        "pin_skipped_reason": attempt["pin_skipped_reason"],
    }


def build_llm_args(model: str, *, temperature: float = 0.0,
                   pin_provider: bool = True) -> dict:
    """The full ``llm_args`` dict recorded for an episode (agent and user alike).

    For OpenRouter models this carries the explicit provider routing
    pin under ``extra_body.provider`` (LiteLLM forwards ``extra_body``
    to the OpenRouter request body). ``provider_pin`` and
    ``pin_skipped_reason`` are always stamped explicitly -- including
    ``provider_pin=None`` plus the reason when pinning is disabled, the
    model is direct, or an openrouter model has no vendor segment -- so
    a skipped pin is never silently dropped (and ``sampling_hash``
    covers the pin state). Direct-provider models get no ``extra_body``.
    The two bookkeeping keys are stripped before the dict is handed to
    tau2/litellm (see ``repair_runner``); the returned dict is the
    recorded identity.
    """
    attempt = provider_pin_attempt_info(model, pin_enabled=pin_provider)
    args: dict[str, Any] = {
        "temperature": temperature,
        "provider_pin": attempt["provider_pin"],
        "pin_skipped_reason": attempt["pin_skipped_reason"],
    }
    if attempt["provider_pin"]:
        args["extra_body"] = {"provider": attempt["provider_pin"]}
    return args


def extract_served_metadata(messages) -> dict:
    """Best-effort served model/provider from tau2/litellm messages.

    tau2 stores the raw litellm response on ``message.raw_data`` (a
    dict with ``model`` and provider hidden params); stubs/other paths
    may expose ``model``/``provider`` attributes directly. Returns
    ``{"served_models": [...], "served_providers": [...]}`` (deduped,
    order-preserved); empty lists when no metadata is available -- the
    pinning *attempt* is still recorded separately per episode.
    """
    models, providers = [], []

    def add(lst, value):
        if value and str(value) not in lst:
            lst.append(str(value))

    for msg in messages or []:
        add(models, getattr(msg, "served_model", None) or getattr(msg, "model", None))
        add(providers, getattr(msg, "served_provider", None) or getattr(msg, "provider", None))
        raw = getattr(msg, "raw_data", None)
        if isinstance(raw, Mapping):
            add(models, raw.get("model"))
            hidden = raw.get("_hidden_params") or {}
            if isinstance(hidden, Mapping):
                add(providers, hidden.get("provider") or hidden.get("custom_provider"))
            add(providers, raw.get("provider"))
    return {"served_models": models, "served_providers": providers}


def _served_vendor(model: str) -> Optional[str]:
    """Vendor segment of a served model string, or None if it carries none.

    ``openai/gpt-4o-mini`` -> ``openai``; ``openrouter/openai/gpt-4o-mini``
    -> ``openai``; bare ``gpt-4o-mini`` -> None.
    """
    parts = [p for p in str(model).lower().split("/") if p]
    if len(parts) < 2:
        return None
    if parts[0] == "openrouter":
        return parts[1] if len(parts) >= 3 else None
    return parts[0]


def verify_provider_pin(*, pin: Optional[Mapping[str, Any]],
                        served_providers=(), served_models=(),
                        requested_model: Optional[str] = None) -> dict:
    """Compare served provider/model against the requested routing pin.

    Returns ``{pin_verified, pin_mismatch, pin_mismatch_detail,
    expected_providers, served_providers, served_models}`` where
    ``pin_verified`` is True (served metadata present and consistent
    with the pin), False (a served provider/vendor or the served model
    name contradicts the pin/model -- ``pin_mismatch`` is then True),
    or None (unknown: no pin was requested, or no served metadata is
    available to check). A mismatch is a *flag*, not a verdict change:
    callers keep the episode code and surface ``pin_mismatch`` so the
    episode is never silently treated as verified.
    """
    providers = [str(p).lower() for p in (served_providers or []) if p]
    models = [str(m) for m in (served_models or []) if m]
    base = {"pin_verified": None, "pin_mismatch": False, "pin_mismatch_detail": None,
            "expected_providers": [], "served_providers": providers,
            "served_models": models}
    if not pin or not (pin.get("only") or pin.get("order")):
        base["pin_mismatch_detail"] = "no provider pin requested/applicable; acceptance unverifiable"
        return base
    expected = {str(p).lower() for p in (pin.get("only") or pin.get("order") or [])}
    base["expected_providers"] = sorted(expected)
    if not providers and not models:
        base["pin_mismatch_detail"] = "served metadata absent; pin acceptance unknown"
        return base

    problems: list[str] = []
    bad_providers = [p for p in providers if p not in expected]
    if bad_providers:
        problems.append(f"served provider(s) {bad_providers} not in pin only={sorted(expected)}")
    vendors = [v for v in (_served_vendor(m) for m in models) if v]
    bad_vendors = [v for v in vendors if v not in expected]
    if not providers and bad_vendors:
        problems.append(f"served model vendor(s) {bad_vendors} not in pin only={sorted(expected)}")
    if requested_model and models:
        expected_name = str(requested_model).lower().rstrip("/").split("/")[-1]
        for served_model in models:
            served_name = served_model.lower().rstrip("/").split("/")[-1]
            if served_name != expected_name and not served_name.startswith(expected_name + "-"):
                problems.append(
                    f"served model {served_model!r} does not match requested model {requested_model!r}")
                break
    if problems:
        base.update({"pin_verified": False, "pin_mismatch": True,
                     "pin_mismatch_detail": "; ".join(problems)})
        return base
    if providers or vendors:
        base["pin_verified"] = True
    else:
        base["pin_mismatch_detail"] = (
            "served model present but no provider/vendor metadata; pin acceptance unknown")
    return base


# --- failure-code / budget mapping ----------------------------------------

# tau2 TerminationReason value -> harness FailureCode. max_steps/timeout/
# context-window are budget stops (steps/wall/tokens), infrastructure and
# unexpected errors are infra; agent/user errors are scored behaviour.
_TERMINATION_CODE = {
    "max_steps": FailureCode.BUDGET_EXCEEDED,
    "timeout": FailureCode.BUDGET_EXCEEDED,
    "context_window_exceeded": FailureCode.BUDGET_EXCEEDED,
    "infrastructure_error": FailureCode.INFRA_ERROR,
    "unexpected_error": FailureCode.INFRA_ERROR,
}


def code_for_termination(termination_reason: Any) -> FailureCode:
    value = str(getattr(termination_reason, "value", termination_reason) or "").lower()
    return _TERMINATION_CODE.get(value, FailureCode.SCORED)


def budget_dict_for_episode(budget: Optional[Budget], *,
                            steps: Optional[float] = None,
                            wall_s: Optional[float] = None,
                            cost_usd: Optional[float] = None,
                            tokens: Optional[float] = None) -> dict:
    """Budget config + which field (if any) was exceeded, for a record."""
    budget = budget or Budget()
    return {
        "budget": budget.to_dict(),
        "budget_exceeded_field": budget.exceeded_field(
            steps=steps, tokens=tokens, wall_s=wall_s, cost_usd=cost_usd),
    }


# --- file helpers ----------------------------------------------------------

def sha256_file(path) -> Optional[str]:
    """SHA-256 hex of a file, or None if missing/unreadable."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def atomic_write_json(path, payload: Any) -> Path:
    """Atomic JSON write mirroring ``RunManifest.flush`` semantics.

    Unique temp file in the destination directory (``tempfile.mkstemp``,
    so concurrent threads/processes never share a temp name), fsync,
    then ``os.replace``; on any failure the temp file is removed and
    the previous destination (if any) is left byte-for-byte intact.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent),
                                      prefix=f".{target.name}.tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2, default=str, sort_keys=True))
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target
