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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAU2_SRC_DEFAULT = Path(r"C:\TRACEBUILD_data\tau2-bench\src")
TAU2_DATA_DEFAULT = Path(r"C:\TRACEBUILD_data\tau2-bench\data")
ENV_PATH = ROOT / ".env"

_bootstrapped = False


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
    _bootstrapped = True
    return status


def tau2_file() -> str:
    """Path of the tau2 package actually imported (for provenance)."""
    import tau2

    return str(Path(tau2.__file__).resolve())
