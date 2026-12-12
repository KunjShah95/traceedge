"""Make the tau2-bench checkout and TRACEBUILD .env importable/available.

tau2 is used from the checkout at C:\\TRACEBUILD_data\\tau2-bench (read-only:
we only import it and run its own runner classes; nothing there is edited).
Its ``src`` directory is put first on ``sys.path`` and ``TAU2_DATA_DIR``
points at its ``data`` directory before any ``tau2`` import happens.

API keys are loaded from C:\\TRACEBUILD\\\\.env by dotenv. Only key *names*
are ever reported by this module -- never values.
"""
from __future__ import annotations

import os
import subprocess
import sys
from importlib import metadata as importlib_metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAU2_SRC_DEFAULT = Path(r"C:\TRACEBUILD_data\tau2-bench\src")
TAU2_DATA_DEFAULT = Path(r"C:\TRACEBUILD_data\tau2-bench\data")
ENV_PATH = ROOT / ".env"

_bootstrapped = False

# Airline inputs whose sha256 is stamped into run meta (policy + tasks).
_AIRLINE_FILES = ("policy.md", "tasks.json", "db.json", "split_tasks.json")


def tau2_version_info(src: Path | None = None) -> dict:
    """tau2 version provenances: installed-dist versions + checkout git sha.

    ``importlib.metadata`` covers pip-installed tau2; the git sha covers
    a bare checkout (the usual case here). Never imports tau2 itself.
    """
    versions = {}
    for name in ("tau2", "tau2-bench", "tau-bench"):
        try:
            versions[name] = importlib_metadata.version(name)
        except importlib_metadata.PackageNotFoundError:
            continue
    git_commit = None
    root = Path(src).parent if src else None
    if root is not None:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(root),
                capture_output=True, text=True, timeout=5, check=False,
            )
            if result.returncode == 0:
                git_commit = (result.stdout or "").strip() or None
        except (OSError, subprocess.SubprocessError):
            git_commit = None
    return {"metadata_versions": versions, "git_commit": git_commit,
            "checkout_root": str(root) if root else None,
            "src": str(src) if src else None}


def _airline_file_sha256s(data_dir: Path | None) -> dict:
    from benchmark.live_repair.harness import sha256_file

    out = {}
    if data_dir is None:
        return out
    airline_dir = Path(data_dir) / "tau2" / "domains" / "airline"
    for name in _AIRLINE_FILES:
        digest = sha256_file(airline_dir / name)
        if digest is not None:
            out[name] = digest
    return out


def bootstrap(tau2_src: Path | None = None) -> dict:
    """Prepare sys.path / env vars. Idempotent. Returns a status dict."""
    global _bootstrapped
    src = Path(tau2_src) if tau2_src else Path(os.environ.get("TAU2_SRC", TAU2_SRC_DEFAULT))
    status: dict = {"tau2_src": str(src), "tau2_src_exists": src.is_dir()}
    if src.is_dir():
        src_str = str(src)
        if src_str not in sys.path:
            sys.path.insert(0, src_str)
        data_dir = TAU2_DATA_DEFAULT if TAU2_DATA_DEFAULT.is_dir() else src.parent / "data"
        os.environ.setdefault("TAU2_DATA_DIR", str(data_dir))
        status["tau2_data_dir"] = os.environ["TAU2_DATA_DIR"]
    # TRACEBUILD src (for traceedge.contracts)
    trace_src = str(ROOT / "src")
    if trace_src not in sys.path:
        sys.path.insert(0, trace_src)
    # Load .env (keys only; dotenv does not print values)
    try:
        from dotenv import load_dotenv

        load_dotenv(ENV_PATH, override=False)
        status["env_loaded_from"] = str(ENV_PATH)
    except Exception as exc:  # pragma: no cover - dotenv missing
        status["env_load_error"] = f"{type(exc).__name__}: {exc}"
    status["key_names_present"] = sorted(
        name
        for name in (
            "OPENROUTER_API_KEY",
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "DEEPSEEK_API_KEY",
        )
        if os.environ.get(name)
    )
    status["tau2_version"] = tau2_version_info(src)
    status["airline_file_sha256"] = _airline_file_sha256s(
        Path(status["tau2_data_dir"]) if status.get("tau2_data_dir") else None)
    _bootstrapped = True
    return status


def tau2_file() -> str:
    """Path of the tau2 package actually imported (for provenance)."""
    import tau2

    return str(Path(tau2.__file__).resolve())
