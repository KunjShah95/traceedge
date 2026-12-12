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
    "episode_code",
    "is_episode_done",
    "partition_resume",
    "classify_endpoint",
    "endpoint_info",
    "build_llm_args",
    "extract_served_metadata",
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
    """Per-episode seed: ``base + int(sha256(f"{task_id}|{arm}|{trial}")[:8], 16)``.

    The same (task, arm, trial) always derives the same seed from a base
    seed; different tasks/arms/trials derive different seeds, so task
    streams are decorrelated (AUDIT_OURS top-10 #8).
    """
    digest = hashlib.sha256(f"{task_id}|{arm}|{trial}".encode("utf-8")).hexdigest()
    return int(base_seed) + int(digest[:8], 16)


# --- config / resume identity --------------------------------------------

def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str, separators=(",", ":"))


def sampling_hash(llm_args_agent: Mapping[str, Any],
                  llm_args_user: Optional[Mapping[str, Any]] = None) -> str:
    payload = {"agent": dict(llm_args_agent),
               "user": dict(llm_args_user) if llm_args_user is not None else dict(llm_args_agent)}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def compute_config_hash(*, model: str, base_seed: int, sampling_hash_value: str,
                        task_set_hash: Optional[str]) -> str:
    """Hash of the resume-identity config (everything except task/arm).

    Resume key is ``(task_id, arm, model, seed, sampling_hash,
    task_set_hash)``; this hash covers the config half (model, base
    seed, sampling, task set), so two episodes are comparable iff their
    config hashes match. The provider pin rides inside ``llm_args`` and
    is therefore covered via ``sampling_hash``; an OpenRouter->direct
    fallback changes the model string and hence the hash.
    """
    payload = {
        "model": model,
        "seed": int(base_seed),
        "sampling_hash": sampling_hash_value,
        "task_set_hash": task_set_hash,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def resume_key(task_id: str, arm: str, model: str, base_seed: int,
               sampling_hash_value: str, task_set_hash: Optional[str]) -> tuple:
    return (str(task_id), arm, model, int(base_seed), sampling_hash_value, task_set_hash)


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


def is_episode_done(episode: Mapping[str, Any], current_config_hash: Optional[str]) -> bool:
    """True iff ``episode`` may be skipped on resume.

    Requires an exact config-hash match (legacy records without one
    never match), no error, and denominator eligibility at the episode
    level: scored and GRADED budget episodes are done; error/infra and
    ungraded budget-stop rows are retriable, never "done".
    """
    if current_config_hash is None or episode.get("config_hash") != current_config_hash:
        return False
    if episode.get("error"):
        return False
    return episode_counts_in_denominator(episode)


def partition_resume(episodes: list[dict], current_config_hash: Optional[str]):
    """Split prior episodes for a resumed run.

    Returns ``(kept, done_keys, mismatch, retriable)`` where ``kept`` are
    the episodes carried into the resumed run (matching config, scored,
    no error), ``done_keys`` their resume keys, ``mismatch`` the dropped
    episodes whose config hash differs (or is absent -- legacy), and
    ``retriable`` the dropped matching-config episodes that errored /
    were infra or budget rows. Mismatched episodes are *dropped* (and
    counted/reported by the caller), never silently mixed into a run
    driven by a different config.
    """
    kept, done_keys, mismatch, retriable = [], set(), [], []
    for ep in episodes or []:
        if ep.get("config_hash") != current_config_hash:
            mismatch.append(ep)
        elif is_episode_done(ep, current_config_hash):
            kept.append(ep)
            done_keys.add((str(ep.get("task_id")), ep.get("arm")))
        else:
            retriable.append(ep)
    return kept, done_keys, mismatch, retriable


# --- provider pinning / endpoint classification ---------------------------

def classify_endpoint(model: str) -> str:
    """Machine-readable endpoint class for a (resolved) model string."""
    if model.startswith("openrouter/"):
        return "openrouter"
    if model.startswith("openai/") or model in ("gpt-4o-mini",) or model.startswith("gpt-"):
        return "openai_direct"
    return "other"


def endpoint_info(requested_model: str, resolved_model: str) -> dict:
    """Endpoint stamp for meta/records, incl. OpenRouter->direct fallback."""
    req_class, res_class = classify_endpoint(requested_model), classify_endpoint(resolved_model)
    return {
        "endpoint_class": res_class,
        "requested_endpoint_class": req_class,
        "requested_model": requested_model,
        "resolved_model": resolved_model,
        "fallback_from_openrouter": req_class == "openrouter" and res_class != "openrouter",
        "provider_pin": provider_pin_for_model(resolved_model),
    }


def provider_pin_for_model(model: str) -> Optional[dict]:
    """OpenRouter routing pin for ``model``, or None if not applicable.

    Known-good mapping first (gpt-4o-mini -> openai); otherwise, for an
    ``openrouter/<vendor>/<model>`` string, the vendor segment is used
    as the sole allowed provider. Returns a fresh dict each call.
    """
    if model in _KNOWN_PROVIDER_BY_MODEL:
        slug = _KNOWN_PROVIDER_BY_MODEL[model]
    elif model.startswith("openrouter/"):
        parts = model.split("/")
        if len(parts) < 3 or not parts[1]:
            return {"attempted": True, "order": [], "only": [], "note": "no vendor segment"}
        slug = parts[1].lower()
    else:
        return None
    return {"order": [slug], "only": [slug], "allow_fallbacks": False}


def build_llm_args(model: str, *, temperature: float = 0.0,
                   pin_provider: bool = True) -> dict:
    """The full ``llm_args`` dict actually sent (agent and user alike).

    For OpenRouter models this carries the explicit provider routing
    pin under ``extra_body.provider`` (LiteLLM forwards ``extra_body``
    to the OpenRouter request body). Direct-provider models get no pin.
    The returned dict is recorded verbatim in every episode record.
    """
    args: dict[str, Any] = {"temperature": temperature}
    if pin_provider:
        pin = provider_pin_for_model(model)
        if pin and pin.get("order"):
            args["extra_body"] = {"provider": pin}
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

    Temp file in the destination directory (``.{name}.tmp<pid>``),
    fsync, then ``os.replace``; on any failure the temp file is removed
    and the previous destination (if any) is left byte-for-byte intact.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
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
